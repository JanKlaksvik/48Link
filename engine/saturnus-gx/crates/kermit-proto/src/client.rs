//! The Kermit client (user Kermit) state machine: we are the host, the
//! calculator is the server.

use crate::time::{Duration, Instant};
use std::collections::VecDeque;
use std::fmt;

use crate::codec::{BlockCheck, CR, Deframer, FrameError, Framing, Packet, parse_frame, unchar};
use crate::params::{InitParams, Negotiated, negotiate};
use crate::prefix::{self, Quoting};

/// Tunables of a [`Client`].
///
/// Non-exhaustive: start from [`Config::default`] and set the fields you
/// need.
#[derive(Clone, Debug)]
#[non_exhaustive]
pub struct Config {
    /// Block check we offer in our Send-Init (default type 3).
    pub block_check: BlockCheck,
    /// `true` (default): we offer QBIN `Y` (no 8th-bit prefixing unless the peer
    /// asks); `false`: we ask for 8th-bit prefixing with `&`.
    pub eight_bit_clean: bool,
    /// `true` (default): we offer REPT `~`; `false`: no repeat compression.
    pub repeat: bool,
    /// Our receive timeout per packet (default 20 s).
    pub timeout: Duration,
    /// Retransmissions per packet before giving up (default 5).
    pub retries: u32,
    /// Retransmissions of the packet that starts a server transaction (the
    /// `C`, `R`, `G` or `I`) while no reply to it has arrived; `None`
    /// (default) means [`Config::retries`]. Once the server answers (its
    /// `S`), [`Config::retries`] applies to the rest of the transaction.
    /// `Some(0)` sends a host command exactly once: a server cannot tell a
    /// resent `C` from a new one and runs it again, while a damaged reply
    /// packet is still re-requested.
    pub first_packet_retries: Option<u32>,
    /// Immediate-NAK window for the first packet (default `None`: off).
    /// When [`Config::first_packet_retries`] forbids another resend of the
    /// packet that starts a transaction, a NAK of it (seq 0) that arrives
    /// within this window after [`Client::poll_output`] handed the packet
    /// out allows exactly one more resend: the server rejected the packet
    /// (damaged on the line, sent while it was busy). The resend goes out
    /// after [`Config::first_packet_nak_grace`] unless the server's `S` (or
    /// another answer) arrives first. A later NAK, a second NAK and a
    /// timeout never allow it. Set it to the time the packet takes on the
    /// wire plus slack: an idle server's periodic NAK is byte-identical to a
    /// rejection, and one that crosses the packet inside the window (the
    /// server did take it) makes the command run twice if its answer takes
    /// longer than the grace.
    pub first_packet_nak_window: Option<Duration>,
    /// Wait after a NAK inside [`Config::first_packet_nak_window`] before
    /// the one resend it allows; `None` (default) means
    /// [`Config::nak_grace`]. Capped by the receive timeout. Further NAKs
    /// while the granted resend waits do not shorten it.
    pub first_packet_nak_grace: Option<Duration>,
    /// Lower bound of [`Config::first_packet_nak_window`]: the time one byte
    /// takes on the link (10 bits / baud, ~1.04 ms at 9600 baud). A NAK that
    /// arrives sooner after the packet was handed out than the packet's
    /// length times this cannot be the server's answer to it (the packet
    /// had not finished arriving): it is stale (input that was waiting, or
    /// the idle server's NAK sent while ours was on the wire). `None`
    /// (default): no lower bound.
    pub first_packet_nak_byte_time: Option<Duration>,
    /// Delay before each packet we send in reply to input (default 0).
    pub packet_pause: Duration,
    /// How long a NAK received while waiting for the reply to the first packet
    /// is tolerated before we resend (default 1 s); such a NAK is usually a
    /// stale one from the idle server.
    pub nak_grace: Duration,
    /// After we ACK the final `B` packet of a receive, keep answering a
    /// retransmitted `B` with the same ACK for this long (default 1 s), in
    /// case our ACK was damaged or lost. `Done` is emitted when the ACK is
    /// queued; the linger emits nothing. [`Client::is_idle`] is false while
    /// it lasts; [`Client::start`] ends it early. `Duration::ZERO` turns it
    /// off. A peer that only retransmits after its own timeout (the TIME
    /// we send, [`Config::timeout`]) is caught only by a linger that long.
    pub linger: Duration,
    /// Receive: most decoded data bytes accepted in one transaction (all
    /// files and server text together); more fails the transaction with
    /// [`Error::TooLarge`] and an E packet. Default 4 MiB, well above the
    /// largest HP object; `None` means no limit.
    pub max_size: Option<usize>,
}

impl Default for Config {
    fn default() -> Self {
        Config {
            block_check: BlockCheck::Type3,
            eight_bit_clean: true,
            repeat: true,
            timeout: Duration::from_secs(20),
            retries: 5,
            first_packet_retries: None,
            first_packet_nak_window: None,
            first_packet_nak_grace: None,
            first_packet_nak_byte_time: None,
            packet_pause: Duration::ZERO,
            nak_grace: Duration::from_secs(1),
            linger: Duration::from_secs(1),
            max_size: Some(DEFAULT_MAX_SIZE),
        }
    }
}

/// Default [`Config::max_size`]: 4 MiB.
const DEFAULT_MAX_SIZE: usize = 4 << 20;

/// A file to send: the name the server should store it under, and its bytes.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct OutgoingFile {
    /// Name sent in the F packet.
    pub name: Vec<u8>,
    /// File contents.
    pub data: Vec<u8>,
}

/// One client transaction.
#[derive(Clone, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub enum Command {
    /// I exchange (parameters only).
    Info,
    /// Send files: S F D.. Z [F D.. Z].. B.
    Send(Vec<OutgoingFile>),
    /// R name; receive the file(s) the server sends back.
    Get(Vec<u8>),
    /// C text (host command); the reply arrives as [`Event::ServerText`].
    Host(Vec<u8>),
    /// G D (directory); the reply arrives as [`Event::ServerText`].
    Directory,
    /// G F: end server mode.
    Finish,
    /// G L: end server mode and log out.
    Logout,
}

/// Something that happened during a transaction.
#[derive(Clone, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub enum Event {
    /// A file starts. Receive: the name from the F packet. Send: the name from
    /// the ACK to F if non-empty, else the name we sent.
    FileStart {
        /// File name.
        name: Vec<u8>,
    },
    /// Decoded data of one received D packet (file transfer only, not X text).
    Data(Vec<u8>),
    /// Send progress after each acknowledged D packet.
    Progress {
        /// Input bytes of the current file acknowledged so far.
        sent: u64,
        /// Size of the current file.
        total: u64,
    },
    /// Z received or acknowledged.
    FileEnd {
        /// The file was discarded (Z data `D`, or we interrupted on an X/Z ACK).
        discarded: bool,
    },
    /// Reply text to Host/Directory.
    ServerText(Vec<u8>),
    /// Terminal failure; the client is idle.
    Error(Error),
    /// Terminal success. The client is idle, or lingers after the final ACK
    /// of a receive ([`Config::linger`]).
    Done,
}

/// Why a transaction failed.
#[derive(Clone, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub enum Error {
    /// Decoded data of an E packet from the peer.
    Remote(Vec<u8>),
    /// Retries exhausted.
    Timeout,
    /// Unexpected packet or undecodable data.
    Protocol(String),
    /// [`Client::cancel`] was called.
    Cancelled,
    /// The received data exceeded [`Config::max_size`]; we sent an E packet.
    TooLarge {
        /// The limit that was exceeded.
        limit: usize,
    },
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Error::Remote(text) => write!(f, "remote error: {}", String::from_utf8_lossy(text)),
            Error::Timeout => f.write_str("timed out: too many retries"),
            Error::Protocol(msg) => write!(f, "protocol error: {msg}"),
            Error::Cancelled => f.write_str("cancelled"),
            Error::TooLarge { limit } => {
                write!(f, "received data exceeds the limit of {limit} bytes")
            }
        }
    }
}

impl std::error::Error for Error {}

/// Default MAXL assumed for the peer before any Send-Init exchange.
const DEFAULT_MAXL: usize = 80;

/// Why [`Client::start`] refused a command.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub enum StartError {
    /// A transaction is already running.
    Busy,
    /// The encoded command data (R name, C text) does not fit in one packet
    /// under the default MAXL of 80 with block check type 1.
    TooLong {
        /// Encoded data length.
        len: usize,
        /// Largest encoded data length that fits.
        max: usize,
    },
}

impl fmt::Display for StartError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            StartError::Busy => f.write_str("a transaction is already running"),
            StartError::TooLong { len, max } => write!(
                f,
                "command too long: {len} encoded bytes, at most {max} fit in one packet"
            ),
        }
    }
}

impl std::error::Error for StartError {}

/// What the reply to the command packet means.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Kind {
    Info,
    Get,
    Text,
    Generic,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Step {
    Init,
    File,
    Data { chunk: usize },
    Eof { discarded: bool, skip_rest: bool },
    Break,
}

#[derive(Debug)]
struct Sending {
    files: Vec<OutgoingFile>,
    idx: usize,
    pos: usize,
    step: Step,
}

#[derive(Debug)]
enum Phase {
    Idle,
    /// Waiting for the reply to the command packet (seq 0).
    Await(Kind),
    /// Receiving a transfer; `text` is Some while in X (text) mode, `file`
    /// is true between an F and its Z.
    Receive {
        text: Option<Vec<u8>>,
        file: bool,
    },
    Send(Sending),
    /// The final ACK of a receive is out; re-ACK a retransmitted B (seq
    /// `self.seq`) until `self.deadline`.
    Linger,
}

/// Sans-IO Kermit client. See the crate documentation for the driver loop.
#[derive(Debug)]
pub struct Client {
    config: Config,
    ours: InitParams,
    deframer: Deframer,
    phase: Phase,
    neg: Option<Negotiated>,
    peer: Option<InitParams>,
    /// Receive: the expected seq. Send: the seq of the packet awaiting its ACK.
    seq: u8,
    last_sent: Vec<u8>,
    queue: VecDeque<(Instant, Vec<u8>)>,
    events: VecDeque<Event>,
    deadline: Option<Instant>,
    retries: u32,
    /// Receive: decoded data bytes accepted in this transaction.
    received: usize,
    /// Await: when the first packet last went out ([`Client::poll_output`])
    /// and its length in bytes.
    first_sent: Option<(Instant, usize)>,
    /// Await: an immediate NAK granted the one extra resend
    /// ([`Config::first_packet_nak_window`]).
    nak_resend: bool,
    /// See [`Client::accepted`].
    accepted: u64,
}

impl Client {
    /// New idle client.
    pub fn new(config: Config) -> Self {
        let ours = InitParams {
            maxl: 94,
            time: config.timeout.as_secs().clamp(1, 94) as u8,
            npad: 0,
            padc: 0,
            eol: CR,
            qctl: b'#',
            qbin: if config.eight_bit_clean { b'Y' } else { b'&' },
            chkt: config.block_check.to_char(),
            rept: if config.repeat { b'~' } else { b' ' },
        };
        Client {
            config,
            ours,
            deframer: Deframer::new(),
            phase: Phase::Idle,
            neg: None,
            peer: None,
            seq: 0,
            last_sent: Vec::new(),
            queue: VecDeque::new(),
            events: VecDeque::new(),
            deadline: None,
            retries: 0,
            received: 0,
            first_sent: None,
            nak_resend: false,
            accepted: 0,
        }
    }

    /// Begin a transaction. First packet is available from
    /// `poll_output(now)` immediately.
    ///
    /// Starts from a clean slate: buffered input, output and events of the
    /// previous transaction that were not polled yet are dropped, and
    /// [`Client::peer_params`] is cleared. A linger after the previous
    /// transaction ([`Config::linger`]) ends.
    ///
    /// Fails with [`StartError::Busy`] while a transaction is running and with
    /// [`StartError::TooLong`] if the encoded command data does not fit in one
    /// packet; the client is unchanged in both cases.
    pub fn start(&mut self, now: Instant, command: Command) -> Result<(), StartError> {
        if !matches!(self.phase, Phase::Idle | Phase::Linger) {
            return Err(StartError::Busy);
        }
        let q = Quoting::default();
        let (kind, data, phase) = match command {
            Command::Info => (b'I', self.ours.encode(), Phase::Await(Kind::Info)),
            Command::Send(files) => (
                b'S',
                self.ours.encode(),
                Phase::Send(Sending {
                    files,
                    idx: 0,
                    pos: 0,
                    step: Step::Init,
                }),
            ),
            Command::Get(name) => (b'R', prefix::encode_all(&name, &q), Phase::Await(Kind::Get)),
            Command::Host(text) => (
                b'C',
                prefix::encode_all(&text, &q),
                Phase::Await(Kind::Text),
            ),
            Command::Directory => (b'G', b"D".to_vec(), Phase::Await(Kind::Text)),
            Command::Finish => (b'G', b"F".to_vec(), Phase::Await(Kind::Generic)),
            Command::Logout => (b'G', b"L".to_vec(), Phase::Await(Kind::Generic)),
        };
        // Commands go out before negotiation: default MAXL, block check 1.
        let max = Packet::max_data(DEFAULT_MAXL, BlockCheck::Type1);
        if data.len() > max {
            return Err(StartError::TooLong {
                len: data.len(),
                max,
            });
        }
        self.deframer.clear();
        self.queue.clear();
        self.events.clear();
        self.neg = None;
        self.peer = None;
        self.seq = 0;
        self.retries = 0;
        self.received = 0;
        self.first_sent = None;
        self.nak_resend = false;
        self.deadline = None;
        self.phase = phase;
        let bytes = Packet::new(0, kind, data).wire(BlockCheck::Type1, &Framing::default());
        self.last_sent = bytes.clone();
        self.queue.push_back((now, bytes));
        Ok(())
    }

    /// Feed bytes read from the link.
    pub fn handle_input(&mut self, now: Instant, bytes: &[u8]) {
        if self.is_idle() {
            self.deframer.clear();
            return;
        }
        self.deframer.push(bytes);
        while !self.is_idle() {
            let Some(frame) = self.deframer.next_frame() else {
                break;
            };
            let check = match self.neg {
                Some(n) if frame.get(3) != Some(&b'S') => n.check,
                _ => BlockCheck::Type1,
            };
            let parsed = parse_frame(&frame, check);
            // SEQ as received, also for frames that fail the check.
            let raw_seq = frame.get(2).map(|&c| unchar(c));
            match self.phase {
                Phase::Idle => {}
                Phase::Await(kind) => self.on_await(now, kind, parsed),
                Phase::Receive { .. } => self.on_receive(now, parsed),
                Phase::Send(_) => self.on_send(now, parsed, raw_seq),
                Phase::Linger => self.on_linger(now, parsed),
            }
        }
        if self.is_idle() {
            self.deframer.clear();
        }
    }

    /// Call when the time from [`Client::next_timeout`] has passed.
    pub fn handle_timeout(&mut self, now: Instant) {
        if self.is_idle() {
            return;
        }
        if let Some(d) = self.deadline
            && now >= d
        {
            self.deadline = None;
            match self.phase {
                Phase::Linger => self.end_linger(),
                // Receiving: NAK the packet we expect (Kermit), not the last ACK.
                Phase::Receive { .. } => {
                    let nak = self.nak();
                    self.retry_with(now, now, nak);
                }
                _ => self.retry(now, now),
            }
        }
    }

    /// Next bytes to write, written atomically (one packet incl. padding and
    /// EOL). None if nothing is due yet at `now` (packet_pause). Keep calling
    /// after Done/Error until None: the final ACK or an E packet may still be
    /// queued.
    pub fn poll_output(&mut self, now: Instant) -> Option<Vec<u8>> {
        match self.queue.front() {
            Some((due, _)) if *due <= now => {}
            _ => return None,
        }
        let (_, bytes) = self.queue.pop_front()?;
        // The linger's deadline is fixed when it starts.
        if !matches!(self.phase, Phase::Idle | Phase::Linger) {
            // Overflow (absurdly large timeout) means no deadline.
            self.deadline = now.checked_add(self.config.timeout);
        }
        if matches!(self.phase, Phase::Await(_)) {
            self.first_sent = Some((now, bytes.len()));
        }
        Some(bytes)
    }

    /// Next event, in order.
    pub fn poll_event(&mut self) -> Option<Event> {
        self.events.pop_front()
    }

    /// Earliest of: when a queued packet becomes due, the retransmit deadline.
    pub fn next_timeout(&self) -> Option<Instant> {
        let due = self.queue.iter().map(|(t, _)| *t).min();
        match (due, self.deadline) {
            (Some(a), Some(b)) => Some(a.min(b)),
            (a, b) => a.or(b),
        }
    }

    /// No transaction running and no linger after one (output may still be
    /// queued).
    pub fn is_idle(&self) -> bool {
        matches!(self.phase, Phase::Idle)
    }

    /// Abort: queue an E packet "Cancelled", emit Error(Cancelled), go idle.
    /// No-op when idle. During the linger after `Done` it only ends the
    /// linger: no E packet, no event.
    pub fn cancel(&mut self, now: Instant) {
        match self.phase {
            Phase::Idle => {}
            Phase::Linger => self.end_linger(),
            _ => self.fail(now, Error::Cancelled, Some(b"Cancelled")),
        }
    }

    /// How many packets of the peer this client has taken as new since it
    /// was made: the server's `S` answering the first packet, each packet
    /// of a receive with the next sequence number, each ACK (or NAK of the
    /// next packet) of the packet we sent. A repeated packet, a NAK, a
    /// damaged packet, an E packet and noise do not count, nor do the
    /// answers that end a transaction (`Done` and `Error` say so). A caller
    /// that sees it unchanged for longer than the client's own retries can
    /// take knows the peer keeps the transaction alive without moving it on.
    pub fn accepted(&self) -> u64 {
        self.accepted
    }

    /// Parameters the peer sent in its S, or ACK to our S/I, in the current
    /// (or last finished) transaction; cleared by [`Client::start`].
    pub fn peer_params(&self) -> Option<InitParams> {
        self.peer
    }

    // ---- helpers ----

    fn check(&self) -> BlockCheck {
        self.neg.map_or(BlockCheck::Type1, |n| n.check)
    }

    fn framing(&self) -> Framing {
        self.neg.map_or_else(Framing::default, |n| n.framing)
    }

    fn send_quoting(&self) -> Quoting {
        self.neg.map_or_else(Quoting::default, |n| n.send)
    }

    fn recv_quoting(&self) -> Quoting {
        self.neg.map_or_else(Quoting::default, |n| n.recv)
    }

    /// When a packet sent in reply to input at `now` becomes due. A pause that
    /// overflows `Instant` is ignored rather than delaying forever.
    fn paused(&self, now: Instant) -> Instant {
        now.checked_add(self.config.packet_pause).unwrap_or(now)
    }

    /// NAK for the expected seq with the negotiated check and framing.
    fn nak(&self) -> Vec<u8> {
        Packet::new(self.seq, b'N', Vec::new()).wire(self.check(), &self.framing())
    }

    /// Queue a new packet in reply to input; it becomes the retransmit copy.
    fn reply(&mut self, now: Instant, bytes: Vec<u8>) {
        self.last_sent = bytes.clone();
        self.deadline = None;
        let due = self.paused(now);
        self.queue.push_back((due, bytes));
    }

    fn reply_packet(&mut self, now: Instant, seq: u8, kind: u8, data: Vec<u8>) {
        let bytes = Packet::new(seq, kind, data).wire(self.check(), &self.framing());
        self.reply(now, bytes);
    }

    /// Count a retry and re-queue `last_sent` due at `due`, or give up.
    fn retry(&mut self, now: Instant, due: Instant) {
        let bytes = self.last_sent.clone();
        self.retry_with(now, due, bytes);
    }

    /// Count a retry and queue `bytes` (not stored as `last_sent`) due at
    /// `due`, or give up.
    fn retry_with(&mut self, now: Instant, due: Instant, bytes: Vec<u8>) {
        self.retries += 1;
        let limit = match (&self.phase, self.config.first_packet_retries) {
            (Phase::Await(_), Some(first)) => first.saturating_add(u32::from(self.nak_resend)),
            _ => self.config.retries,
        };
        if self.retries > limit {
            self.fail(now, Error::Timeout, Some(b"Too many retries"));
        } else {
            self.deadline = None;
            self.queue.push_back((due, bytes));
        }
    }

    fn stale_nak(&mut self, now: Instant) {
        self.nak_wait(now, self.config.nak_grace);
    }

    /// Resend (or give up) at `now + grace` at the latest.
    fn nak_wait(&mut self, now: Instant, grace: Duration) {
        // A grace period that overflows `Instant` leaves the deadline as is.
        if let Some(grace) = now.checked_add(grace) {
            self.deadline = Some(self.deadline.map_or(grace, |d| d.min(grace)));
        }
    }

    /// A NAK of seq `seq` while awaiting the answer to the first packet.
    /// Inside [`Config::first_packet_nak_window`] (and not before the
    /// packet's wire time, [`Config::first_packet_nak_byte_time`]), with the
    /// first-packet budget spent and no extra resend granted yet, it grants
    /// one; while that resend waits, a NAK changes nothing; otherwise it is
    /// a stale NAK.
    fn await_nak(&mut self, now: Instant, seq: u8) {
        let Some(first) = self.config.first_packet_retries else {
            return self.stale_nak(now);
        };
        if self.nak_resend && self.retries <= first {
            // The granted resend is pending: keep its deadline.
            return;
        }
        if let (Some(window), Some((sent, len))) =
            (self.config.first_packet_nak_window, self.first_sent)
            && seq == 0
            && !self.nak_resend
            && self.retries >= first
        {
            let since = now.saturating_duration_since(sent);
            // The packet's wire time; an overflow means it never ends.
            let wire = match self.config.first_packet_nak_byte_time {
                None => Some(Duration::ZERO),
                Some(byte) => u32::try_from(len).ok().and_then(|n| byte.checked_mul(n)),
            };
            if wire.is_some_and(|wire| since >= wire) && since <= window {
                self.nak_resend = true;
                let grace = self
                    .config
                    .first_packet_nak_grace
                    .unwrap_or(self.config.nak_grace);
                return self.nak_wait(now, grace);
            }
        }
        self.stale_nak(now);
    }

    fn finish(&mut self, event: Event) {
        self.events.push_back(event);
        self.phase = Phase::Idle;
        self.deadline = None;
    }

    /// Done after the final ACK to B (queued at `now`): linger for
    /// [`Config::linger`] after it goes out, or go idle at once.
    fn finish_lingering(&mut self, now: Instant) {
        self.finish(Event::Done);
        // A linger that overflows `Instant` would never end: skip it.
        if let Some(end) = self.paused(now).checked_add(self.config.linger)
            && !self.config.linger.is_zero()
        {
            self.phase = Phase::Linger;
            self.deadline = Some(end);
        }
    }

    fn end_linger(&mut self) {
        self.phase = Phase::Idle;
        self.deadline = None;
        self.deframer.clear();
    }

    /// Drop queued copies of `bytes` that have not gone out yet: the reply
    /// that made them obsolete has arrived.
    fn drop_queued(&mut self, bytes: &[u8]) {
        self.queue.retain(|(_, b)| b.as_slice() != bytes);
    }

    /// Queue an E packet (if `text`), emit Error, go idle. Output still queued
    /// (a held-back ACK, D or F) is dropped first so nothing follows the E.
    fn fail(&mut self, now: Instant, err: Error, text: Option<&[u8]>) {
        self.queue.clear();
        if let Some(text) = text {
            let data = prefix::encode_all(text, &self.send_quoting());
            let bytes = Packet::new(self.seq, b'E', data).wire(self.check(), &self.framing());
            self.queue.push_back((now, bytes));
        }
        self.finish(Event::Error(err));
    }

    fn protocol(&mut self, now: Instant, msg: String, text: &[u8]) {
        self.fail(now, Error::Protocol(msg), Some(text));
    }

    fn remote(&mut self, data: &[u8], q: &Quoting) {
        let text = prefix::decode(data, q).unwrap_or_else(|_| data.to_vec());
        self.finish(Event::Error(Error::Remote(text)));
    }

    /// Decode received data, failing the transaction on a prefix error.
    fn decode(&mut self, now: Instant, data: &[u8], q: &Quoting) -> Option<Vec<u8>> {
        match prefix::decode(data, q) {
            Ok(v) => Some(v),
            Err(e) => {
                self.protocol(now, e.to_string(), b"Bad prefix");
                None
            }
        }
    }

    // ---- receiving ----

    fn on_await(&mut self, now: Instant, kind: Kind, parsed: Result<Packet, FrameError>) {
        let Ok(p) = parsed else { return };
        match p.kind {
            b'N' => self.await_nak(now, p.seq),
            b'E' => {
                if kind == Kind::Info {
                    self.finish(Event::Done);
                } else {
                    self.remote(&p.data, &Quoting::default());
                }
            }
            b'S' if p.seq == 0 => {
                let theirs = InitParams::decode(&p.data);
                let n = negotiate(&self.ours, &theirs);
                self.peer = Some(theirs);
                // The ACK to S uses type 1 but already the peer's framing.
                let bytes =
                    Packet::new(0, b'Y', self.ours.encode()).wire(BlockCheck::Type1, &n.framing);
                self.reply(now, bytes);
                self.neg = Some(n);
                self.seq = 1;
                self.retries = 0;
                self.accepted += 1;
                self.phase = Phase::Receive {
                    text: None,
                    file: false,
                };
            }
            b'Y' if p.seq == 0 => match kind {
                Kind::Info => {
                    self.peer = Some(InitParams::decode(&p.data));
                    self.finish(Event::Done);
                }
                Kind::Text => {
                    if !p.data.is_empty() {
                        let Some(text) = self.decode(now, &p.data, &Quoting::default()) else {
                            return;
                        };
                        self.events.push_back(Event::ServerText(text));
                    }
                    self.finish(Event::Done);
                }
                Kind::Generic => self.finish(Event::Done),
                Kind::Get => {
                    self.protocol(now, "unexpected ACK to R".to_string(), b"Unexpected packet")
                }
            },
            _ => {}
        }
    }

    fn on_receive(&mut self, now: Instant, parsed: Result<Packet, FrameError>) {
        let n = self.seq;
        let p = match parsed {
            Ok(p) => p,
            Err(FrameError::BadCheck) => {
                // Not stored as last_sent: a duplicate still gets the last ACK.
                let nak = self.nak();
                let due = self.paused(now);
                self.retry_with(now, due, nak);
                return;
            }
            Err(FrameError::BadLength) => return,
        };
        if p.kind == b'E' {
            let q = self.recv_quoting();
            self.remote(&p.data, &q);
            return;
        }
        if p.seq != n {
            if p.seq == (n + 63) % 64 && p.kind != b'N' {
                // The previous packet again: the last ACK again, counted as
                // a retry (only a new packet resets the count), so a peer
                // replaying one packet cannot hold the transaction open.
                let due = self.paused(now);
                self.retry(now, due);
            }
            return;
        }
        if p.kind != b'N' {
            // Packet n arrived: a NAK for it still queued is obsolete.
            let nak = self.nak();
            self.drop_queued(&nak);
        }
        let q = self.recv_quoting();
        match p.kind {
            b'F' | b'D' | b'Z' => {
                let Some(data) = self.decode(now, &p.data, &q) else {
                    return;
                };
                if p.kind == b'D' && !self.accept(now, data.len()) {
                    return;
                }
                let Phase::Receive { text, file } = &mut self.phase else {
                    return;
                };
                match (p.kind, text.as_mut()) {
                    (b'F', _) => {
                        *text = None;
                        *file = true;
                        self.events.push_back(Event::FileStart { name: data });
                    }
                    (b'D', Some(buf)) => buf.extend_from_slice(&data),
                    (b'D', None) => self.events.push_back(Event::Data(data)),
                    (_, Some(_)) => {
                        let buf = text.take().unwrap_or_default();
                        self.events.push_back(Event::ServerText(buf));
                    }
                    (_, None) => {
                        *file = false;
                        self.events.push_back(Event::FileEnd {
                            discarded: data == b"D",
                        });
                    }
                }
            }
            b'X' => {
                if let Phase::Receive { text, .. } = &mut self.phase {
                    *text = Some(Vec::new());
                }
            }
            b'A' => {}
            b'B' => {
                let open = match &self.phase {
                    Phase::Receive { text, file } => *file || text.is_some(),
                    _ => false,
                };
                if open {
                    // Acknowledging it would pass off a truncated file (or
                    // reply text) as a success.
                    self.protocol(
                        now,
                        "B before the Z of the current file".to_string(),
                        b"Unexpected B",
                    );
                    return;
                }
                self.reply_packet(now, n, b'Y', Vec::new());
                self.finish_lingering(now);
                return;
            }
            b'N' => return,
            other => {
                self.protocol(
                    now,
                    format!("unexpected packet {:?}", char::from(other)),
                    b"Unexpected packet",
                );
                return;
            }
        }
        self.reply_packet(now, n, b'Y', Vec::new());
        self.seq = (n + 1) % 64;
        self.retries = 0;
        self.accepted += 1;
    }

    /// Count `len` received data bytes against [`Config::max_size`]; false
    /// (and the transaction failed) if they do not fit.
    fn accept(&mut self, now: Instant, len: usize) -> bool {
        self.received = self.received.saturating_add(len);
        match self.config.max_size {
            Some(limit) if self.received > limit => {
                self.fail(now, Error::TooLarge { limit }, Some(b"Too large"));
                false
            }
            _ => true,
        }
    }

    /// After the final ACK: answer a retransmitted B with the same ACK (one
    /// pending copy at most); anything else is ignored.
    fn on_linger(&mut self, now: Instant, parsed: Result<Packet, FrameError>) {
        if let Ok(p) = parsed
            && p.kind == b'B'
            && p.seq == self.seq
            && !self.queue.iter().any(|(_, b)| *b == self.last_sent)
        {
            let due = self.paused(now);
            self.queue.push_back((due, self.last_sent.clone()));
        }
    }

    // ---- sending ----

    fn on_send(&mut self, now: Instant, parsed: Result<Packet, FrameError>, raw_seq: Option<u8>) {
        let n = self.seq;
        let init = matches!(&self.phase, Phase::Send(s) if s.step == Step::Init);
        let p = match parsed {
            Ok(p) => p,
            Err(FrameError::BadCheck) => {
                // A damaged reply for the outstanding packet acts as a NAK.
                // Anything else (e.g. a late duplicate ACK(0) to S, which uses
                // check type 1) is ignored.
                if raw_seq == Some(n) {
                    let due = self.paused(now);
                    self.retry(now, due);
                }
                return;
            }
            Err(FrameError::BadLength) => return,
        };
        match p.kind {
            b'E' => {
                let q = self.recv_quoting();
                self.remote(&p.data, &q);
            }
            b'Y' if p.seq == n => {
                self.drop_obsolete_retry();
                self.on_ack(now, &p.data);
            }
            b'N' if p.seq == (n + 1) % 64 => {
                self.drop_obsolete_retry();
                self.on_ack(now, &[]);
            }
            b'N' if p.seq == n => {
                if init {
                    self.stale_nak(now);
                } else {
                    let due = self.paused(now);
                    self.retry(now, due);
                }
            }
            _ => {}
        }
    }

    /// Packet n is acknowledged: a retransmission of it still queued (from a
    /// NAK or damaged reply in the same input, or held back by
    /// `packet_pause`) would only delay the next packet.
    fn drop_obsolete_retry(&mut self) {
        let sent = std::mem::take(&mut self.last_sent);
        self.drop_queued(&sent);
        self.last_sent = sent;
    }

    fn send_next(&mut self, now: Instant, kind: u8, data: Vec<u8>) {
        self.seq = (self.seq + 1) % 64;
        self.reply_packet(now, self.seq, kind, data);
    }

    fn max_data(&self) -> usize {
        let maxl = self.neg.map_or(DEFAULT_MAXL, |n| usize::from(n.peer_maxl));
        Packet::max_data(maxl, self.check())
    }

    fn sending(&mut self) -> Option<&mut Sending> {
        match &mut self.phase {
            Phase::Send(s) => Some(s),
            _ => None,
        }
    }

    fn on_ack(&mut self, now: Instant, data: &[u8]) {
        self.retries = 0;
        self.accepted += 1;
        let Some(step) = self.sending().map(|s| s.step) else {
            return;
        };
        match step {
            Step::Init => {
                let theirs = InitParams::decode(data);
                self.peer = Some(theirs);
                self.neg = Some(negotiate(&self.ours, &theirs));
                self.next_file(now);
            }
            Step::File => {
                let name = if data.is_empty() {
                    self.sending()
                        .and_then(|s| s.files.get(s.idx))
                        .map(|f| f.name.clone())
                        .unwrap_or_default()
                } else {
                    let q = self.recv_quoting();
                    let Some(name) = self.decode(now, data, &q) else {
                        return;
                    };
                    name
                };
                self.events.push_back(Event::FileStart { name });
                self.next_data(now);
            }
            Step::Data { chunk } => {
                let Some(s) = self.sending() else { return };
                s.pos += chunk;
                let sent = s.pos as u64;
                let total = s.files.get(s.idx).map_or(0, |f| f.data.len()) as u64;
                self.events.push_back(Event::Progress { sent, total });
                if data == b"X" || data == b"Z" {
                    if let Some(s) = self.sending() {
                        s.step = Step::Eof {
                            discarded: true,
                            skip_rest: data == b"Z",
                        };
                    }
                    let d = prefix::encode_all(b"D", &self.send_quoting());
                    self.send_next(now, b'Z', d);
                } else {
                    self.next_data(now);
                }
            }
            Step::Eof {
                discarded,
                skip_rest,
            } => {
                self.events.push_back(Event::FileEnd { discarded });
                if let Some(s) = self.sending() {
                    s.idx = if skip_rest { s.files.len() } else { s.idx + 1 };
                }
                self.next_file(now);
            }
            Step::Break => self.finish(Event::Done),
        }
    }

    /// Send F for the current file, or B when all files are done. Fails the
    /// transaction if the encoded name does not fit in one packet.
    fn next_file(&mut self, now: Instant) {
        let max = self.max_data();
        let q = self.send_quoting();
        let Some(s) = self.sending() else { return };
        let encoded = s.files.get(s.idx).map(|f| {
            let (enc, used) = prefix::encode(&f.name, &q, max);
            (enc, used == f.name.len())
        });
        match encoded {
            Some((_, false)) => {
                self.protocol(
                    now,
                    format!("file name does not fit in a packet of {max} data bytes"),
                    b"File name too long",
                );
            }
            Some((name, true)) => {
                s.pos = 0;
                s.step = Step::File;
                self.send_next(now, b'F', name);
            }
            None => {
                s.step = Step::Break;
                self.send_next(now, b'B', Vec::new());
            }
        }
    }

    /// Send the next D chunk of the current file, or Z at its end.
    fn next_data(&mut self, now: Instant) {
        let max = self.max_data();
        let q = self.send_quoting();
        let Some(s) = self.sending() else { return };
        let rest = s
            .files
            .get(s.idx)
            .and_then(|f| f.data.get(s.pos..))
            .unwrap_or_default();
        if rest.is_empty() {
            s.step = Step::Eof {
                discarded: false,
                skip_rest: false,
            };
            self.send_next(now, b'Z', Vec::new());
        } else {
            let (enc, used) = prefix::encode(rest, &q, max);
            s.step = Step::Data { chunk: used };
            self.send_next(now, b'D', enc);
        }
    }
}

/// Test helpers shared by trace tests.
#[cfg(test)]
#[allow(clippy::unwrap_used, clippy::expect_used)]
pub(crate) mod test_support {
    use super::*;
    use crate::trace::{self, Direction};

    /// Replay `trace` at a fixed `now`: Out lines must match `poll_output`, In
    /// lines are fed to `handle_input`. Returns the client and all events.
    pub(crate) fn replay_client(cmd: Command, config: Config, text: &str) -> (Client, Vec<Event>) {
        let now = Instant::now();
        let mut c = Client::new(config);
        c.start(now, cmd).unwrap();
        let mut events = Vec::new();
        for (i, (dir, bytes)) in trace::parse(text).unwrap().into_iter().enumerate() {
            match dir {
                Direction::Out => {
                    let got = c.poll_output(now);
                    assert_eq!(
                        got.as_deref().map(trace::escape),
                        Some(trace::escape(&bytes)),
                        "trace entry {i}: expected output > {}",
                        trace::escape(&bytes)
                    );
                }
                Direction::In => c.handle_input(now, &bytes),
            }
            while let Some(e) = c.poll_event() {
                events.push(e);
            }
        }
        let extra = c.poll_output(now);
        assert_eq!(
            extra.as_deref().map(trace::escape),
            None,
            "unexpected trailing output"
        );
        (c, events)
    }

    /// [`replay_client`] returning only the events.
    pub(crate) fn replay(cmd: Command, config: Config, text: &str) -> Vec<Event> {
        replay_client(cmd, config, text).1
    }
}

