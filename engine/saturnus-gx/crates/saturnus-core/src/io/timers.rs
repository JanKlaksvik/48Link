//! The two HP48 hardware timers (wiki: hardware/timers).
//!
//! TIMER2 is a 32-bit down-counter clocked at 8192 Hz; TIMER1 is a 4-bit
//! down-counter clocked at 16 Hz (once every 512 TIMER2 ticks). Both expire
//! when they count through zero, i.e. when their most significant bit becomes
//! set (wiki: questions/timer-expiry-semantics, wiki: emulators/emu48 SP8).
//!
//! A TIMER2 read returns the counter as it stands, also right after an
//! expiry that the CPU has not vectored for yet: just after the wrap it
//! reads #FFFFFFFF and then keeps counting down. Holding the read at
//! #FFFFFFFF until the CPU vectors (an earlier reading of wiki:
//! emulators/emu48 SP43) deadlocks the 48SX ROM: its handler, entered for
//! a key while TIMER2 expires, waits at #009B9-#009BD for TIMER2's nibble
//! 1 to change (wiki: hardware/timers "TIMER2 read during service").

/// TIMER2 rate: ticks per second.
pub const TICKS_PER_SECOND: u32 = 8192;
/// Number of TIMER2 ticks per TIMER1 tick (TIMER1 runs at 16 Hz).
pub const T2_TICKS_PER_T1_TICK: u32 = 512;

/// Control bit 0: XTRA for TIMER1, TRUN (timer run) for TIMER2.
pub const CTRL_XTRA_OR_RUN: u8 = 1;
/// Control bit 1: raise an interrupt when the timer has expired.
pub const CTRL_INT: u8 = 2;
/// Control bit 2: wake the CPU from SHUTDN when the timer has expired.
pub const CTRL_WAKE: u8 = 4;
/// Control bit 3: service request ("timer needs service"), computed on read.
pub const CTRL_SRQ: u8 = 8;

/// State of TIMER1 and TIMER2 with their control nibbles.
#[derive(Clone, Debug, PartialEq, Eq, Default)]
pub struct Timers {
    /// TIMER1 value (4 bits).
    pub t1: u8,
    /// TIMER2 value (32 bits).
    pub t2: u32,
    /// TIMER1 control nibble, stored bits 0-2 only.
    pub t1_ctrl: u8,
    /// TIMER2 control nibble, stored bits 0-2 only.
    pub t2_ctrl: u8,
    /// TIMER2 ticks accumulated towards the next TIMER1 decrement (0..512).
    pub(crate) t1_phase: u32,
    /// Last evaluated interrupt level of TIMER1.
    pub(crate) t1_irq: bool,
    /// Last evaluated interrupt level of TIMER2.
    pub(crate) t2_irq: bool,
    /// Latched rising edge of either interrupt level.
    pub(crate) irq_edge: bool,
}

impl Timers {
    /// Power-on state: both timers 0, stopped, no interrupts.
    pub fn new() -> Self {
        Self::default()
    }

    /// Whether TIMER2 is counting (TRUN, control bit 0).
    pub fn t2_running(&self) -> bool {
        self.t2_ctrl & CTRL_XTRA_OR_RUN != 0
    }

    fn t1_msb(&self) -> bool {
        self.t1 & 0x8 != 0
    }

    fn t2_msb(&self) -> bool {
        self.t2 & 0x8000_0000 != 0
    }

    /// Advance both timers by `ticks` 8192-Hz ticks.
    ///
    /// Time is skipped in bulk up to the next MSB transition of either timer,
    /// where the interrupt levels are re-evaluated, so a large batch costs
    /// only a few steps and still catches every expiry.
    pub fn tick(&mut self, ticks: u32) {
        let mut remaining = ticks;
        while remaining > 0 && self.t2_running() {
            let step = remaining.min(self.ticks_until_event());
            self.advance(step);
            self.update_irq();
            remaining -= step;
        }
    }

    /// Advance by `n` ticks, assuming no MSB transition happens strictly
    /// before the last of them.
    fn advance(&mut self, n: u32) {
        self.t2 = self.t2.wrapping_sub(n);
        // TIMER1 only advances while TIMER2 runs (wiki: emulators/emu48 SP39).
        let total = self.t1_phase + n % T2_TICKS_PER_T1_TICK;
        let decrements = n / T2_TICKS_PER_T1_TICK + total / T2_TICKS_PER_T1_TICK;
        self.t1_phase = total % T2_TICKS_PER_T1_TICK;
        // Only the low 4 bits matter, so reduce the decrement count mod 16.
        self.t1 = (self.t1.wrapping_sub((decrements % 16) as u8)) & 0xF;
    }

    /// Re-evaluate both interrupt levels and latch a rising edge.
    fn update_irq(&mut self) {
        let t1_level = self.t1_msb() && self.t1_ctrl & CTRL_INT != 0;
        let t2_level = self.t2_msb() && self.t2_ctrl & CTRL_INT != 0;
        if t1_level && !self.t1_irq {
            self.irq_edge = true;
        }
        if t2_level && !self.t2_irq {
            self.irq_edge = true;
        }
        self.t1_irq = t1_level;
        self.t2_irq = t2_level;
    }

    /// CPU write of the TIMER1 value. Reloading the value it already holds
    /// keeps the running 1/16 s period; a different value restarts it
    /// (wiki: emulators/emu48 SP4/SP12).
    pub fn write_t1(&mut self, v: u8) {
        let v = v & 0xF;
        if v != self.t1 {
            self.t1_phase = 0;
        }
        self.t1 = v;
        self.update_irq();
    }

    /// CPU write of TIMER2 nibble `idx` (0 = least significant, 0..8).
    /// Counting continues.
    pub fn write_t2_nibble(&mut self, idx: u8, v: u8) {
        let shift = u32::from(idx & 7) * 4;
        self.t2 = (self.t2 & !(0xF << shift)) | (u32::from(v & 0xF) << shift);
        self.update_irq();
    }

    /// CPU read of TIMER2 nibble `idx` (0 = least significant, 0..8): the
    /// running counter, whether or not its interrupt has been taken.
    pub fn read_t2_nibble(&self, idx: u8) -> u8 {
        ((self.t2 >> (u32::from(idx & 7) * 4)) & 0xF) as u8
    }

    /// CPU write of the TIMER1 control nibble; bit 3 (SRQ) is read-only.
    pub fn write_t1_ctrl(&mut self, v: u8) {
        self.t1_ctrl = v & 0x7;
        self.update_irq();
    }

    /// CPU write of the TIMER2 control nibble; bit 3 (SRQ) is read-only.
    pub fn write_t2_ctrl(&mut self, v: u8) {
        self.t2_ctrl = v & 0x7;
        self.update_irq();
    }

    /// SRQ bit for a timer: expired and either INT or WAKE enabled.
    ///
    /// Computed on every read rather than stored (inferred from Voyage p.203
    /// and emu48's "control bits re-evaluated after every timer read or
    /// write"; wiki: emulators/emu48).
    fn srq(msb: bool, ctrl: u8) -> u8 {
        if msb && ctrl & (CTRL_INT | CTRL_WAKE) != 0 {
            CTRL_SRQ
        } else {
            0
        }
    }

    /// CPU read of the TIMER1 control nibble: stored bits 0-2 | computed SRQ.
    pub fn read_t1_ctrl(&self) -> u8 {
        self.t1_ctrl | Self::srq(self.t1_msb(), self.t1_ctrl)
    }

    /// CPU read of the TIMER2 control nibble: stored bits 0-2 | computed SRQ.
    pub fn read_t2_ctrl(&self) -> u8 {
        self.t2_ctrl | Self::srq(self.t2_msb(), self.t2_ctrl)
    }

    /// Return and clear the latched rising edge of a timer interrupt level.
    pub fn take_interrupt(&mut self) -> bool {
        std::mem::take(&mut self.irq_edge)
    }

    /// Whether either timer requests a wake-up from SHUTDN: expired with the
    /// WAKE bit set.
    pub fn wake(&self) -> bool {
        (self.t1_msb() && self.t1_ctrl & CTRL_WAKE != 0)
            || (self.t2_msb() && self.t2_ctrl & CTRL_WAKE != 0)
    }

    /// Ticks until the next MSB change of either timer, or `u32::MAX` when
    /// TIMER2 is stopped (then neither timer moves). Lets the machine skip
    /// time while the CPU is in SHUTDN.
    pub fn ticks_until_event(&self) -> u32 {
        if !self.t2_running() {
            return u32::MAX;
        }
        let t2 = if self.t2_msb() {
            // Drop from 0x80000000.. down to 0x7FFFFFFF.
            self.t2 - 0x7FFF_FFFF
        } else {
            // Count through zero into 0xFFFFFFFF.
            self.t2 + 1
        };
        let t1_steps = if self.t1_msb() {
            u32::from(self.t1) - 7
        } else {
            u32::from(self.t1) + 1
        };
        let t1 = t1_steps * T2_TICKS_PER_T1_TICK - self.t1_phase;
        t1.min(t2)
    }
}


#[cfg(test)]
mod read_during_service_tests {
    use super::*;

    /// TIMER2 expires while the CPU is in service (the interrupt is not
    /// vectored yet): reads show #FFFFFFFF just after the wrap and then
    /// follow the counter, so a handler that waits for a nibble to change
    /// gets out (the 48SX ROM at #009B9-#009BD).
    #[test]
    fn t2_reads_keep_counting_after_an_untaken_expiry() {
        let mut t = Timers::new();
        t.write_t2_ctrl(CTRL_XTRA_OR_RUN | CTRL_INT);
        t.t2 = 1;
        t.tick(2);
        assert!(t.take_interrupt());
        let read = |t: &Timers| {
            (0..8)
                .rev()
                .fold(0u32, |a, i| (a << 4) | u32::from(t.read_t2_nibble(i)))
        };
        assert_eq!(read(&t), 0xFFFF_FFFF);
        assert_eq!(
            t.read_t2_ctrl() & CTRL_SRQ,
            CTRL_SRQ,
            "service request stays up"
        );
        let nibble1 = t.read_t2_nibble(1);
        t.tick(16);
        assert_eq!(read(&t), 0xFFFF_FFEF);
        assert_ne!(t.read_t2_nibble(1), nibble1);
        // A write reads back as written.
        t.write_t2_nibble(7, 0);
        assert_eq!(t.read_t2_nibble(7), 0);
    }
}
