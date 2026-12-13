//! Stereo observation stream for one writer and any number of control-thread readers.
//! No locks or allocation in push. Requires native 64-bit atomics.
use std::collections::HashMap;
use std::sync::atomic::{fence, AtomicI64, AtomicU64, AtomicUsize, Ordering::*};
use std::sync::{atomic::AtomicBool, Arc, Weak};

const CAPACITY: usize = 4096;

/// Assigned by the host adapter. Labels are display-only.
#[derive(Debug, PartialEq, Eq, Clone, Copy, Hash)]
pub struct Source {
    pub session: u128,
    pub instance: u128,
    pub point: u32,
    pub generation: u64,
}

struct Ring {
    live: AtomicBool,
    source: Source,
    rate: u32,
    revision: AtomicU64,
    start: AtomicI64,
    used: AtomicUsize,
    head: AtomicUsize,
    samples: Box<[AtomicU64]>,
}

pub struct Writer(Arc<Ring>);
#[derive(Clone)]
pub struct Reader(Arc<Ring>);

pub struct Window {
    pub source: Source,
    pub rate: u32,
    pub revision: u64,
    pub start: i64,
    pub frames: Vec<[f32; 2]>,
}

/// Allocate on the control thread during attachment.
pub fn stream(source: Source, rate: u32) -> (Writer, Reader) {
    assert!(rate > 0);
    let ring = Arc::new(Ring {
        live: AtomicBool::new(true),
        source,
        rate,
        revision: AtomicU64::new(0),
        start: AtomicI64::new(0),
        used: AtomicUsize::new(0),
        head: AtomicUsize::new(0),
        samples: (0..CAPACITY).map(|_| AtomicU64::new(0)).collect(),
    });
    (Writer(ring.clone()), Reader(ring))
}

impl Writer {
    /// Call at transport stop or when a subscription is suspended.
    pub fn reset(&mut self) {
        let r = &self.0;
        r.revision.fetch_add(1, Relaxed);
        fence(Release);
        r.used.store(0, Relaxed);
        r.revision.fetch_add(1, Release);
    }

    pub fn push(&mut self, start: i64, frames: &[[f32; 2]]) {
        self.publish(start, frames.len(), |i| frames[i]);
    }

    /// Publish a host block without interleaving it in temporary storage.
    pub fn push_planar(&mut self, start: i64, left: &[f32], right: &[f32]) -> bool {
        if left.len() != right.len() {
            return false;
        }
        self.publish(start, left.len(), |i| [left[i], right[i]]);
        true
    }

    fn publish(&mut self, start: i64, count: usize, frame: impl Fn(usize) -> [f32; 2]) {
        if count == 0 {
            return;
        }
        let r = &self.0;
        // Odd during mutation. A reader that observes any changed field must
        // see this invalidation before it accepts a snapshot.
        r.revision.fetch_add(1, Relaxed);
        fence(Release);
        let mut head = r.head.load(Relaxed);
        let old = r.used.load(Relaxed);
        let contiguous = r.start.load(Relaxed).checked_add(old as i64) == Some(start);
        let history = if contiguous { old } else { 0 };
        let used = (history + count).min(CAPACITY);
        for i in count.saturating_sub(CAPACITY)..count {
            let [l, right] = frame(i);
            let stereo = u64::from(l.to_bits()) | (u64::from(right.to_bits()) << 32);
            r.samples[head].store(stereo, Relaxed);
            head = (head + 1) % CAPACITY;
        }
        r.head.store(head, Relaxed);
        r.used.store(used, Relaxed);
        r.start
            .store(start.saturating_add(count as i64 - used as i64), Relaxed);
        r.revision.fetch_add(1, Release);
    }
}

impl Drop for Writer {
    fn drop(&mut self) {
        self.reset();
        self.0.live.store(false, Release);
    }
}

impl Reader {
    /// Single-attempt audio-thread copy. Only consume the output on Some.
    /// The revision identifies the publication, independently of ring wrap.
    pub fn copy_latest(&self, left: &mut [f32], right: &mut [f32]) -> Option<u64> {
        let r = &self.0;
        let count = left.len();
        let revision = r.revision.load(Acquire);
        if revision & 1 != 0 || count == 0 || count != right.len() || count > r.used.load(Relaxed) {
            return None;
        }
        let first = r.head.load(Relaxed) + CAPACITY - count;
        for i in 0..count {
            let bits = r.samples[(first + i) % CAPACITY].load(Relaxed);
            left[i] = f32::from_bits(bits as u32);
            right[i] = f32::from_bits((bits >> 32) as u32);
        }
        fence(Acquire);
        (revision == r.revision.load(Relaxed)).then_some(revision)
    }

    /// One attempt. If the writer overtakes the copy, poll again on the next UI tick.
    pub fn since(&self, previous: u64) -> Option<Window> {
        let r = &self.0;
        let revision = r.revision.load(Acquire);
        if revision <= previous || revision & 1 != 0 {
            return None;
        }
        let start = r.start.load(Relaxed);
        let used = r.used.load(Relaxed);
        if used == 0 {
            return None;
        }
        let first = r.head.load(Relaxed) + CAPACITY - used;
        let frames = (first..first + used)
            .map(|i| {
                let bits = r.samples[i % CAPACITY].load(Relaxed);
                [
                    f32::from_bits(bits as u32),
                    f32::from_bits((bits >> 32) as u32),
                ]
            })
            .collect();
        fence(Acquire);
        if revision != r.revision.load(Relaxed) {
            return None;
        }
        Some(Window {
            source: r.source,
            rate: r.rate,
            revision,
            start,
            frames,
        })
    }
}

/// Control-thread directory. Give each open project a unique runtime session ID.
pub struct Session {
    id: u128,
    generation: u64,
    points: HashMap<(u128, u32), Weak<Ring>>,
}

impl Session {
    pub fn new(id: u128) -> Self {
        Self {
            id,
            generation: 0,
            points: HashMap::new(),
        }
    }

    pub fn attach(&mut self, instance: u128, point: u32, rate: u32) -> Option<(Source, Writer)> {
        self.points
            .retain(|_, ring| ring.upgrade().is_some_and(|r| r.live.load(Acquire)));
        if rate == 0 || self.points.contains_key(&(instance, point)) {
            return None;
        }
        self.generation = self.generation.checked_add(1)?;
        let source = Source {
            session: self.id,
            instance,
            point,
            generation: self.generation,
        };
        let (writer, _) = stream(source, rate);
        self.points
            .insert((instance, point), Arc::downgrade(&writer.0));
        Some((source, writer))
    }

    pub fn reader(&self, source: Source) -> Option<Reader> {
        let ring = self
            .points
            .get(&(source.instance, source.point))?
            .upgrade()?;
        (ring.source == source && ring.live.load(Acquire)).then_some(Reader(ring))
    }
}
