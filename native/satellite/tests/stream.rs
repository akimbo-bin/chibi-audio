use carrier_satellite::{stream, Source};

const BUS: Source = Source {
    session: 7,
    instance: 19,
    point: 2,
    generation: 1,
};

#[test]
fn a_full_wrap_is_fresh_and_repeated_reads_are_not() {
    let (mut writer, reader) = stream(BUS, 48000);
    assert!(reader.since(0).is_none());
    writer.push(0, &[[0.5, -0.5]; 4096]);
    let first = reader.since(0).unwrap();
    assert_eq!(first.source, BUS);
    assert_eq!(first.rate, 48000);
    assert_eq!(first.frames.len(), 4096);
    assert!(reader.since(first.revision).is_none());
    writer.push(4096, &[[0.2, 0.1]; 4096]);
    let next = reader.since(first.revision).unwrap();
    assert_eq!(next.start, 4096);
    assert_eq!(next.frames, vec![[0.2, 0.1]; 4096]);
    assert!(next.revision > first.revision);
}

#[test]
fn seeks_and_stops_never_leak_old_audio() {
    let (mut writer, reader) = stream(BUS, 96000);
    writer.push(-2, &[[0.1, 0.2]; 2]);
    writer.push(0, &[[0.3, 0.4]; 3]);
    let window = reader.since(0).unwrap();
    assert_eq!(window.start, -2);
    assert_eq!(window.frames.len(), 5);
    writer.push(12, &[[0.5, 0.6]]);
    assert_eq!(reader.since(0).unwrap().frames, vec![[0.5, 0.6]]);
    writer.push(1, &[[0.7, 0.8]]);
    assert_eq!(reader.since(0).unwrap().start, 1);
    writer.reset();
    assert!(reader.since(0).is_none());
    writer.push(2, &[[0.0, 0.0]]);
    assert_eq!(reader.since(0).unwrap().frames.len(), 1);
    drop(writer);
    assert!(reader.since(0).is_none());
}

#[test]
fn session_refuses_duplicate_points_and_invalidates_old_routes_on_reload() {
    use carrier_satellite::Session;
    let mut session = Session::new(7);
    let mut other = Session::new(8);
    let (old, mut writer) = session.attach(19, 2, 48000).unwrap();
    assert!(session.attach(19, 2, 48000).is_none());
    assert!(session.attach(19, 3, 48000).is_some());
    let (_, _other_writer) = other.attach(19, 2, 48000).unwrap();
    assert!(other.reader(old).is_none());
    writer.push(0, &[[1.0, 0.0]]);
    let reader = session.reader(old).unwrap();
    assert!(reader.since(0).is_some());
    drop(writer);
    assert!(session.reader(old).is_none());
    let (new, _replacement) = session.attach(19, 2, 48000).unwrap();
    assert_ne!(old, new);
    assert!(reader.since(0).is_none());
    assert!(session.reader(old).is_none());
    assert!(session.reader(new).is_some());
}

#[test]
fn concurrent_polling_never_splices_two_incompatible_blocks() {
    use std::sync::atomic::{AtomicBool, Ordering};
    let (mut writer, reader) = stream(BUS, 48000);
    let done = AtomicBool::new(false);
    let mut last = 0;
    std::thread::scope(|scope| {
        scope.spawn(|| {
            for i in 1..=2000 {
                let value = i as f32;
                // An apparent seek each time invalidates the preceding block.
                writer.push(0, &[[value, -value]; 127]);
            }
            done.store(true, Ordering::Release);
        });
        while !done.load(Ordering::Acquire) {
            if let Some(window) = reader.since(last) {
                last = window.revision;
                let value = window.frames[0][0];
                assert_eq!(window.frames, vec![[value, -value]; 127]);
            }
        }
    });
    assert_eq!(
        reader.since(0).unwrap().frames,
        vec![[2000.0, -2000.0]; 127]
    );
}

#[test]
fn oversized_block_preserves_the_latest_samples_in_time_order() {
    let (mut writer, reader) = stream(BUS, 48000);
    let frames: Vec<_> = (0..5000).map(|n| [n as f32, -(n as f32)]).collect();
    writer.push(100, &frames);
    writer.push(5100, &[[0.0, 0.0]]);
    let result = reader.since(0).unwrap();
    assert_eq!(result.start, 1005);
    assert_eq!(result.frames[..4095], frames[905..]);
    assert_eq!(result.frames[4095], [0.0, 0.0]);
}

#[test]
fn planar_keys_are_chronological_and_require_a_complete_live_window() {
    let (mut writer, reader) = stream(BUS, 48000);
    let (mut l, mut r) = ([0.; 3], [0.; 3]);
    assert!(reader.copy_latest(&mut l, &mut r).is_none());
    assert!(!writer.push_planar(0, &[1.], &[]));
    assert!(writer.push_planar(0, &[1., 2.], &[-1., -2.]));
    assert!(reader.copy_latest(&mut l, &mut r).is_none());
    assert!(writer.push_planar(2, &[3., 4.], &[-3., -4.]));
    let revision = reader.copy_latest(&mut l, &mut r).unwrap();
    assert_eq!(l, [2., 3., 4.]);
    assert_eq!(r, [-2., -3., -4.]);
    assert_eq!(reader.since(0).unwrap().revision, revision);
    assert!(reader.copy_latest(&mut l, &mut r[..1]).is_none());
    assert!(reader.copy_latest(&mut [], &mut []).is_none());
    writer.reset();
    assert!(reader.copy_latest(&mut l, &mut r).is_none());
}
