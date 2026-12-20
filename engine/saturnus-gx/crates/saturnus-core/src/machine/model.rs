//! Supported calculator models and what each one wires behind its chip
//! selects.
//!
//! Every model has the same six controllers in the Clarke (48SX) or Yorke
//! (48GX, 49G) chip: NCE1, HDW, NCE2, CE1, CE2, NCE3 (wiki:
//! hardware/memory-controller "Controller model (Giesselink)"). What sits
//! behind them differs per model; [`HardwareProfile`] describes it and
//! [`super::Hardware`] decodes accesses through it. Power-on is the same on
//! every model: all controllers except NCE1 are unconfigured, the I/O
//! registers cleared, the bank latch (where fitted) cleared; the ROM
//! configures memory itself (wiki: hardware/memory-controller, tutorial
//! p. 99, 151; Voyage p. 87, 130).

use std::str::FromStr;

use crate::bus::Chip;
use crate::error::Error;
use crate::io::Key;

use super::hardware::Port;

/// A supported calculator model.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Model {
    /// HP48 SX: Clarke, 2 MHz, 256 KB ROM, 32 KB RAM, two 128 KB card
    /// ports on CE1 and CE2.
    Hp48sx,
    /// HP48 GX: Yorke, 4 MHz, 512 KB ROM (upper half through DA19),
    /// 128 KB RAM, CE1 bank latch, port 1 on CE2, banked port 2 on NCE3
    /// (wiki: hardware/hp48gx).
    Hp48gx,
    /// HP 38G: Yorke, 4 MHz, 512 KB OTP ROM, 32 KB RAM that the ROM puts
    /// at #F0000, no card ports (wiki: hardware/hp38g).
    Hp38g,
    /// HP49G: Yorke, 4 MHz, 2 MB flash on NCE1 banked by the CE1 latch,
    /// 512 KB RAM on NCE2, CE2 and NCE3, its own keyboard matrix (wiki:
    /// hardware/hp49g).
    Hp49g,
    /// HP 39G: the 49G board cut to a 1 MB mask ROM on NCE1, banked by the
    /// CE1 latch, and 256 KB RAM on NCE2; nothing on CE2 or NCE3; the
    /// 49G keyboard matrix with the 39G's labels (wiki: hardware/hp39g-40g).
    Hp39g,
    /// HP 40G: the 39G hardware without IR, running the same ROM, which
    /// tells the two apart by a strap (wiki: hardware/hp39g-40g,
    /// questions/hp39g-40g-model-detection).
    Hp40g,
    /// HP 42S: a Pioneer-series machine on the Lewis chip (1LR2), about
    /// 1 MHz, 64 KB ROM at #00000, 8 KB RAM at #50000, the Lewis display
    /// and register block at #40000, a 131x16 LCD, 37 keys, no card ports
    /// and no serial port (wiki: hardware/hp42s, hardware/lewis).
    Hp42s,
    /// HP 27S: the 42S's board (one Lewis, ROM at #00000, display and
    /// registers at #40000, 8 KB RAM at #50000, 131x16 LCD) with the 27S's
    /// keyboard and 64 KB ROM (wiki: hardware/hp27s, hardware/saturn-models).
    Hp27s,
    /// HP 17BII: the 42S's board with the 17B keyboard, a 64 KB ROM
    /// (English) or 96 KB (international: a 32 KB language ROM at
    /// #20000), and a clock with alarm (wiki: hardware/hp17bii).
    Hp17bii,
    /// HP 17B: the 17BII's predecessor on the same board and keyboard
    /// matrix, 64 or 96 KB ROM as the 17BII (wiki: hardware/hp17bii).
    Hp17b,
    /// HP 28S: a Clamshell machine on two Lewis chips, master and slave;
    /// 128 KB ROM at #00000, 32 KB RAM at #C0000 (aliased at #D0000), the
    /// slave's display and register block at #FF800 and the master's at
    /// #FFC00, a 137x32 LCD split between them, no card ports and no
    /// serial port (wiki: hardware/hp28s, hardware/lewis).
    Hp28s,
    /// HP 19BII: the 28S's two-Lewis board and map with the 19BII's
    /// keyboard, a 128 KB ROM, 8 KB of RAM that the ROM uses at
    /// #C4000-#C7FFF, the 137x32 LCD and a clock with appointment alarms;
    /// no serial port (wiki: hardware/hp19bii).
    Hp19bii,
}

/// Which Lewis board a model has, if any.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LewisBoard {
    /// One Lewis chip, its block at #40000 and RAM at #50000 (42S, 27S,
    /// 17B, 17BII; wiki: hardware/lewis "Memory map").
    Pioneer,
    /// Two Lewis chips, master and slave, their blocks at #FFC00 and
    /// #FF800 and RAM at #C0000 (28S, 19BII; wiki: hardware/hp28s,
    /// hardware/hp19bii).
    Clamshell,
}

/// What a configurable chip select drives on a model.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ChipRole {
    /// Nothing: reads return the open-bus value, writes are ignored.
    Empty,
    /// Built-in RAM of this many nibbles.
    Ram(usize),
    /// A card slot; the card in this port answers, if any.
    Card(Port),
    /// A card slot seen through the bank latch: the window shows one
    /// 128 KB bank of the card, selected by latch bits 0-4 (48GX port 2;
    /// wiki: hardware/memory-controller "Bank switching on the 48GX").
    BankedCard(Port),
    /// The bank-select latch: any read in the window latches nibble
    /// address bits A1-A6 (wiki: hardware/memory-controller; Mastracci
    /// 4.4, Teuwen 4, tutorial p. 158).
    BankLatch,
}

/// The per-model hardware description consumed by [`super::Hardware`].
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct HardwareProfile {
    /// Device behind CE1.
    pub ce1: ChipRole,
    /// Device behind CE2.
    pub ce2: ChipRole,
    /// Device behind NCE3.
    pub nce3: ChipRole,
    /// NCE3 shares its Yorke pin with ROM address line A19, switched by
    /// DA19 (#129 bit 3): DA19 = 1 gives A19 to the ROM; DA19 = 0 mirrors
    /// the lower 256 KB of ROM at #80000 and lets NCE3 select its device
    /// only while the latch's BEN bit is set (48GX; wiki:
    /// questions/da19-polarity, emulators/emu48 SP9/SP16). The 49G's pin
    /// is always NCE3 (wiki: hardware/hp49g).
    pub nce3_shares_a19: bool,
    /// Writes in the bank-latch window latch their address as reads do.
    /// Not on the 48GX (Giesselink: its slot 2 write-protect line gates
    /// the latch); yes on the 49G (tutorial p. 163-165; wiki:
    /// hardware/hp49g).
    pub latch_writes: bool,
    /// While #11C bit 3 is set, NCE3 accesses go to the NCE1 device (the
    /// 49G's flash write path; wiki: hardware/hp49g "Controllers").
    pub nce3_flash_path: bool,
    /// SHUTDN clears the bank latch, as on the 48GX (wiki: emulators/emu48
    /// SP23). Not on the 49G: its ROM executes SHUTDN with the OS running
    /// from a switched bank and resumes there, so a cleared latch would
    /// pull bank 0 under the running code (ROM 2.15, 2.10 and 1.19-6 boot
    /// traces; wiki: hardware/hp49g).
    pub shutdn_clears_latch: bool,
    /// Largest card image per port (port 1, port 2) in bytes, 0 for a
    /// model without card slots.
    pub card_max_bytes: [usize; 2],
    /// I/O register bits the board holds high whatever the CPU writes, as
    /// (window offset, nibble mask): a model strap the ROM reads to tell
    /// boards with one ROM apart. The 40G reads #11A bit 3 (the IR
    /// receive sample) as 1: it has no IR receiver (see [`Model::Hp40g`]).
    pub io_strap: Option<(u8, u8)>,
    /// The Lewis chip's fixed memory map instead of the Clarke/Yorke
    /// controllers: ROM, the display and register block(s) and RAM sit at
    /// fixed addresses and CONFIG does not move them (42S, 28S; wiki:
    /// hardware/lewis "Memory map", questions/lewis-memory-map). `None`
    /// on the 48-family models.
    pub lewis: Option<LewisBoard>,
}

impl HardwareProfile {
    /// The role of `chip` (HDW is the I/O window and NCE2 the built-in RAM
    /// on every model; both report [`ChipRole::Empty`] here and are
    /// decoded separately).
    pub fn role(&self, chip: Chip) -> ChipRole {
        match chip {
            Chip::Ce1 => self.ce1,
            Chip::Ce2 => self.ce2,
            Chip::Nce3 => self.nce3,
            Chip::Hdw | Chip::Nce2 => ChipRole::Empty,
        }
    }

    /// The chip select a card port hangs on, if the model has that port.
    pub fn port_chip(&self, port: Port) -> Option<Chip> {
        [Chip::Ce1, Chip::Ce2, Chip::Nce3].into_iter().find(
            |&c| matches!(self.role(c), ChipRole::Card(p) | ChipRole::BankedCard(p) if p == port),
        )
    }
}

const KB: usize = 1024;

/// The international 17B and 17BII ROM image: 64 KB plus a 32 KB
/// language ROM.
pub const INTL_17B_BYTES: usize = 96 * KB;

/// 48SX: CE1 = port 1, CE2 = port 2, NCE3 unused (wiki:
/// hardware/memory-controller "Modules on the HP48"). Cards up to 128 KB:
/// an SX port shows no more (wiki: hardware/card-ports, emulators/emu48
/// "an SX sees only the first 128 KB").
const HP48SX: HardwareProfile = HardwareProfile {
    ce1: ChipRole::Card(Port::One),
    ce2: ChipRole::Card(Port::Two),
    nce3: ChipRole::Empty,
    nce3_shares_a19: false,
    latch_writes: false,
    nce3_flash_path: false,
    shutdn_clears_latch: true,
    card_max_bytes: [128 * KB, 128 * KB],
    io_strap: None,
    lewis: None,
};

/// 48GX: CE1 = bank latch, CE2 = port 1, NCE3 = port 2 (wiki:
/// hardware/memory-controller, Mastracci 2.4). Port 1 takes 32 or 128 KB
/// cards, port 2 up to 32 banks of 128 KB (wiki: hardware/card-ports
/// "Ports as the OS sees them", Mastracci 4.3).
const HP48GX: HardwareProfile = HardwareProfile {
    ce1: ChipRole::BankLatch,
    ce2: ChipRole::Card(Port::One),
    nce3: ChipRole::BankedCard(Port::Two),
    nce3_shares_a19: true,
    latch_writes: false,
    nce3_flash_path: false,
    shutdn_clears_latch: true,
    card_max_bytes: [128 * KB, 4096 * KB],
    io_strap: None,
    lewis: None,
};

/// 38G: a 48G without card connectors (wiki: hardware/hp38g). Inferred,
/// not sourced: RAM on NCE2 as on the 48G, the CE1 bank latch and the
/// DA19/A19 pin as on the 48G (its 512 KB ROM needs A19), nothing behind
/// CE2 and NCE3 (wiki: questions/hp38g-memory-controllers).
const HP38G: HardwareProfile = HardwareProfile {
    ce1: ChipRole::BankLatch,
    ce2: ChipRole::Empty,
    nce3: ChipRole::Empty,
    nce3_shares_a19: true,
    latch_writes: false,
    nce3_flash_path: false,
    shutdn_clears_latch: true,
    card_max_bytes: [0, 0],
    io_strap: None,
    lewis: None,
};

/// 49G: NCE1 = 2 MB flash banked by the CE1 latch, which reads and
/// writes clock; CE2 and NCE3 = 128 KB RAM each (port 1); NCE3 is also the
/// flash write path while #11C bit 3 is set; the A19/NCE3 pin is always
/// NCE3; no card slots (wiki: hardware/hp49g "Controllers (Giesselink)",
/// questions/hp49g-ram-controllers).
const HP49G: HardwareProfile = HardwareProfile {
    ce1: ChipRole::BankLatch,
    ce2: ChipRole::Ram(2 * 128 * KB),
    nce3: ChipRole::Ram(2 * 128 * KB),
    nce3_shares_a19: false,
    latch_writes: true,
    nce3_flash_path: true,
    shutdn_clears_latch: false,
    card_max_bytes: [0, 0],
    io_strap: None,
    lewis: None,
};

/// 39G/40G: the 49G wiring minus what was cut (wiki: hardware/hp39g-40g,
/// "1 MB ROM and 256 KB RAM instead of 2 MB flash and 512 KB RAM"). The
/// CE1 bank latch is the 49G's, clocked by reads and writes, and SHUTDN
/// leaves it alone as on the 49G (inferred from the shared design). CE2
/// and NCE3, the 49G's ERAM, are empty and there is no flash write path
/// (inferred; the ROM's CONFIG sequence parks both, see
/// wiki: questions/hp39g-40g-memory-map).
const HP39G: HardwareProfile = HardwareProfile {
    ce1: ChipRole::BankLatch,
    ce2: ChipRole::Empty,
    nce3: ChipRole::Empty,
    nce3_shares_a19: false,
    latch_writes: true,
    nce3_flash_path: false,
    shutdn_clears_latch: false,
    card_max_bytes: [0, 0],
    io_strap: None,
    lewis: None,
};

/// 40G: the 39G wiring with #11A bit 3 held high.
const HP40G: HardwareProfile = HardwareProfile {
    io_strap: Some((0x1A, 0x8)),
    ..HP39G
};

/// 42S, 27S, 17B, 17BII: the Lewis chip's fixed map; no chip select is configurable, no
/// card port, no bank latch (wiki: hardware/lewis). The CE/NCE roles are
/// unused.
const HP42S: HardwareProfile = HardwareProfile {
    ce1: ChipRole::Empty,
    ce2: ChipRole::Empty,
    nce3: ChipRole::Empty,
    nce3_shares_a19: false,
    latch_writes: false,
    nce3_flash_path: false,
    shutdn_clears_latch: false,
    card_max_bytes: [0, 0],
    io_strap: None,
    lewis: Some(LewisBoard::Pioneer),
};

/// 28S: two Lewis chips on their fixed map (wiki: hardware/hp28s,
/// questions/lewis-memory-map); nothing configurable, as on the 42S.
const HP28S: HardwareProfile = HardwareProfile {
    lewis: Some(LewisBoard::Clamshell),
    ..HP42S
};

impl Model {
    /// Every model, in declaration order.
    pub const ALL: [Model; 12] = [
        Model::Hp48sx,
        Model::Hp48gx,
        Model::Hp38g,
        Model::Hp49g,
        Model::Hp39g,
        Model::Hp40g,
        Model::Hp42s,
        Model::Hp27s,
        Model::Hp17bii,
        Model::Hp17b,
        Model::Hp28s,
        Model::Hp19bii,
    ];

    /// The Pioneer models on one Lewis chip (42S, 27S, 17BII, 17B): the
    /// fixed Lewis map, the 131x16 LCD, no serial port, no card port, no
    /// RPL (wiki: hardware/lewis, hardware/saturn-models).
    pub fn is_pioneer(self) -> bool {
        self.hardware().lewis == Some(LewisBoard::Pioneer)
    }

    /// The models on the Lewis chip: the Pioneers, the 28S and the 19BII. None has a
    /// serial port or a card port, and none runs the 48's RPL system
    /// (wiki: hardware/lewis, hardware/saturn-models).
    pub fn is_lewis(self) -> bool {
        self.hardware().lewis.is_some()
    }

    /// The display's size in pixels, width by height: 131x64 on the
    /// 48-family models, 131x16 on the Pioneers, 137x32 on the 28S and
    /// 19BII (wiki: hardware/display, hardware/lewis, hardware/hp28s,
    /// hardware/hp19bii).
    pub fn lcd_size(self) -> (usize, usize) {
        match self.hardware().lewis {
            None => (super::LCD_WIDTH, super::LCD_HEIGHT),
            Some(LewisBoard::Pioneer) => (super::LCD_WIDTH, super::LCD_HEIGHT_42S),
            Some(LewisBoard::Clamshell) => (super::LCD_WIDTH_28S, super::LCD_HEIGHT_28S),
        }
    }

    /// Short lowercase name as the CLI and the oracle use it.
    pub fn name(self) -> &'static str {
        match self {
            Model::Hp48sx => "48sx",
            Model::Hp48gx => "48gx",
            Model::Hp38g => "38g",
            Model::Hp49g => "49g",
            Model::Hp39g => "39g",
            Model::Hp40g => "40g",
            Model::Hp42s => "42s",
            Model::Hp27s => "27s",
            Model::Hp17bii => "17bii",
            Model::Hp17b => "17b",
            Model::Hp28s => "28s",
            Model::Hp19bii => "19bii",
        }
    }

    /// What the model wires behind its chip selects.
    pub(crate) fn hardware(self) -> &'static HardwareProfile {
        match self {
            Model::Hp48sx => &HP48SX,
            Model::Hp48gx => &HP48GX,
            Model::Hp38g => &HP38G,
            Model::Hp49g => &HP49G,
            Model::Hp39g => &HP39G,
            Model::Hp40g => &HP40G,
            Model::Hp42s | Model::Hp27s | Model::Hp17bii | Model::Hp17b => &HP42S,
            Model::Hp28s | Model::Hp19bii => &HP28S,
        }
    }

    /// Range the ROM lets ON+ / ON- move the contrast in: 3-19 on the 48SX,
    /// 9-24 on the 48GX, 38G, 49G, 39G and 40G (wiki: emulators/emu48
    /// Display, from the KML 2.0 documentation; Voyage p. 193 agrees for
    /// the SX; wiki: hardware/hp39g-40g "Display"), 15-31 on the 42S (wiki:
    /// hardware/hp42s "Summary"), and 15-31 on the 27S, 17BII and 17B
    /// (wiki: hardware/hp27s, hardware/hp17bii, from KML 2.0), 16-31 on
    /// the 28S and 19BII (wiki: hardware/hp28s, hardware/hp19bii, from KML
    /// 2.0).
    /// Informational; the hardware register takes any value 0-31.
    pub fn contrast_range(self) -> std::ops::RangeInclusive<u8> {
        match self {
            Model::Hp48sx => 3..=19,
            Model::Hp28s | Model::Hp19bii => 16..=31,
            m if m.is_pioneer() => 15..=31,
            _ => 9..=24,
        }
    }

    /// The contrast the ROM sets at power-on, observed after a cold start
    /// (wiki: hardware/hp48sx, hardware/hp48gx, hardware/hp38g,
    /// hardware/hp49g, hardware/hp39g-40g, hardware/hp42s): the front end
    /// renders it properly dark. 11 on the 48SX (ROM J), 14 on the 48GX
    /// (R), 38G (A) and 49G (1.19-6 and 2.10), 12 on the 39G/40G, 22 on
    /// the 42S (C), 22 on the 27S, 17BII and 17B (the reset value KML 2.0
    /// gives; wiki: hardware/hp27s, hardware/hp17bii), 22 on the 28S and
    /// 19BII (KML 2.0; wiki: hardware/hp28s, hardware/hp19bii).
    pub fn default_contrast(self) -> u8 {
        match self {
            Model::Hp48sx => 11,
            Model::Hp39g | Model::Hp40g => 12,
            Model::Hp42s
            | Model::Hp27s
            | Model::Hp17bii
            | Model::Hp17b
            | Model::Hp28s
            | Model::Hp19bii => 22,
            Model::Hp48gx | Model::Hp38g | Model::Hp49g => 14,
        }
    }

    /// Size of the packed system ROM image in bytes (two nibbles per
    /// byte): 256 KB SX, 512 KB GX (wiki: hardware/hp48gx), 2 MB 49G flash
    /// (wiki: hardware/hp49g), 1 MB 39G/40G mask ROM (wiki:
    /// hardware/hp39g-40g), 64 KB 42S, 27S, 17B and English 17BII (wiki:
    /// hardware/hp42s, hardware/saturn-models); the international 17B's and
    /// 17BII's 96 KB is [`Model::accepts_rom_len`]'s second size; 128 KB
    /// on the 28S and 19BII (wiki: hardware/hp28s, hardware/hp19bii).
    pub fn rom_bytes(self) -> usize {
        match self {
            Model::Hp42s | Model::Hp27s | Model::Hp17bii | Model::Hp17b => 64 * KB,
            Model::Hp28s | Model::Hp19bii => 128 * KB,
            Model::Hp48sx => 256 * KB,
            Model::Hp48gx | Model::Hp38g => 512 * KB,
            Model::Hp49g => 2048 * KB,
            Model::Hp39g | Model::Hp40g => 1024 * KB,
        }
    }

    /// Whether a ROM file of `len` bytes has a size [`super::Machine::new`]
    /// accepts: the packed image, or for the 49G, 39G and 40G also the
    /// same unpacked (one nibble per byte, twice the size; hpcalc's
    /// `rom.39g` is in that form), and for the 17B and 17BII also the
    /// 96 KB international image: the 64 KB main ROM at #00000 and the
    /// 32 KB language ROM at #20000, in one file (wiki: hardware/hp17bii).
    pub fn accepts_rom_len(self, len: usize) -> bool {
        len == self.rom_bytes()
            || (matches!(self, Model::Hp49g | Model::Hp39g | Model::Hp40g)
                && len == 2 * self.rom_bytes())
            || (matches!(self, Model::Hp17bii | Model::Hp17b) && len == INTL_17B_BYTES)
    }

    /// Built-in RAM on NCE2 in nibbles: 32 KB SX, 128 KB GX (wiki:
    /// hardware/hp48gx), 256 KB 49G (wiki: hardware/hp49g, the IRAM half;
    /// the other 256 KB sit on CE2 and NCE3), 8 KB on the 42S (wiki:
    /// hardware/hp42s; the 32 KB upgrade is not modelled), 32 KB on the
    /// 28S (wiki: hardware/hp28s), 8 KB on the 19BII, repeating through
    /// the 28S's RAM window: its ROM reads and writes RAM only at
    /// #C4000-#C7FFF (traced; wiki: hardware/hp19bii).
    pub fn ram_nibbles(self) -> usize {
        match self {
            Model::Hp28s => 2 * 32 * KB,
            Model::Hp42s | Model::Hp27s | Model::Hp17bii | Model::Hp17b | Model::Hp19bii => {
                2 * 8 * KB
            }
            Model::Hp48sx => 2 * 32 * KB,
            Model::Hp48gx => 2 * 128 * KB,
            Model::Hp38g => 2 * 32 * KB,
            Model::Hp49g | Model::Hp39g | Model::Hp40g => 2 * 256 * KB,
        }
    }

    /// CPU clock in Hz: 2 MHz on the SX (wiki: hardware/hp48sx), 4 MHz on
    /// the Yorke models (wiki: hardware/hp48gx "~4 MHz", hardware/hp49g),
    /// 1 MHz on the 42S (wiki: hardware/hp42s "about 1 MHz"; the Lewis
    /// RATE register's effect on the clock is not modelled), and the same
    /// on the 27S, 17BII and 17B (inferred: the same board). The 28S
    /// is taken as the same (inferred: the same chip; wiki:
    /// questions/lewis-clock-and-rate).
    pub fn clock_hz(self) -> u32 {
        match self {
            m if m.is_lewis() => 1_000_000,
            Model::Hp48sx => 2_000_000,
            _ => 4_000_000,
        }
    }

    /// Cycle table: the SASM counts on the 48SX's Clarke, the Meta Kernel
    /// counts the Saturn tutorial gives for the G series on every Yorke
    /// model (wiki: hardware/saturn-cpu "Timing", emulators/emu48 SP1).
    /// The 42S's Lewis takes the SASM counts as the Clarke does (inferred:
    /// the same 1LT8 CPU core; no Lewis cycle table is documented).
    pub(crate) fn cycle_table(self) -> crate::cpu::CycleTable {
        match self {
            Model::Hp48sx
            | Model::Hp42s
            | Model::Hp27s
            | Model::Hp17bii
            | Model::Hp17b
            | Model::Hp28s
            | Model::Hp19bii => crate::cpu::CycleTable::Sasm,
            _ => crate::cpu::CycleTable::MetaKernel,
        }
    }

    /// Calibration of instruction time, in per mille of the cycle table's
    /// count: the factor that makes the HP Museum summation benchmark take
    /// as long as on the real machines (wiki:
    /// questions/instruction-speed-vs-hardware,
    /// sources/hpmuseum-summation-benchmark). **Calibration, not a
    /// documented hardware figure**: with the SASM counts (48SX) and the
    /// Meta Kernel counts (Yorke models) plus the 13% display stall, the
    /// ROMs run n = 1000 in 75.4 s (48SX, real 95.5 s), 41.2 / 40.5 s
    /// (48GX sum / FOR, real 55 / 54 s) and 40.2 / 41.8 s (49G ROM 2.10,
    /// real 47.8 / 51.0 s). The 38G is taken as a 48G and the 39G and 40G
    /// as a 49G (inferred: same chip and memory types; no benchmark). The
    /// 42S runs the table counts at its documented clock, unscaled: no
    /// benchmark of a real 42S has been compared yet.
    pub fn cycle_scale_permille(self) -> u32 {
        match self {
            Model::Hp42s
            | Model::Hp27s
            | Model::Hp17bii
            | Model::Hp17b
            | Model::Hp28s
            | Model::Hp19bii => 1000,
            Model::Hp48sx => 1267,
            Model::Hp48gx | Model::Hp38g => 1335,
            Model::Hp49g | Model::Hp39g | Model::Hp40g => 1205,
        }
    }

    /// Keyboard: the 48 matrix on the 48SX and 48GX, the same matrix with
    /// the 38G's labels on the 38G (wiki: hardware/hp38g "Keyboard"), the
    /// 49G's own matrix, and that matrix with the 39G's labels on the 39G
    /// and 40G (wiki: hardware/hp39g-40g "Keyboard"), and the 42S's own
    /// 6 x 7 matrix (wiki: hardware/hp42s "Keyboard"); the 27S and the
    /// 17B/17BII put their own keys on that matrix (wiki: hardware/hp27s,
    /// hardware/hp17bii "Keyboard"); the 28S has its own 7 x 12 matrix
    /// (wiki: hardware/hp28s "Keyboard"), and the 19BII its keys on that
    /// matrix (wiki: hardware/hp19bii "Keyboard").
    pub(crate) fn keyboard_layout(self) -> crate::io::Layout {
        match self {
            Model::Hp28s => crate::io::Layout::Hp28,
            Model::Hp19bii => crate::io::Layout::Hp19,
            Model::Hp42s => crate::io::Layout::Hp42,
            Model::Hp27s => crate::io::Layout::Hp27,
            Model::Hp17bii | Model::Hp17b => crate::io::Layout::Hp17,
            Model::Hp48sx | Model::Hp48gx => crate::io::Layout::Hp48,
            Model::Hp38g => crate::io::Layout::Hp38,
            Model::Hp49g => crate::io::Layout::Hp49,
            Model::Hp39g | Model::Hp40g => crate::io::Layout::Hp39,
        }
    }

    /// Whether the model has a serial port (a UART): every model but the
    /// Lewis ones (the Pioneers, the 28S and the 19BII), whose only I/O is the
    /// infrared printer LED (wiki: hardware/hp42s, hardware/hp28s,
    /// hardware/saturn-models).
    pub fn has_serial(self) -> bool {
        !self.is_lewis()
    }

    /// Largest card image `port` accepts, in bytes; 0 when the model has no
    /// such slot.
    pub fn card_max_bytes(self, port: Port) -> usize {
        self.hardware().card_max_bytes[port.index()]
    }

    /// Whether the model's keyboard has `k` (wiki: hardware/keyboard; the
    /// 48 and 49G matrices differ).
    pub fn has_key(self, k: Key) -> bool {
        k.position(self.keyboard_layout()).is_some()
    }

    /// Every key of the model's keyboard, ON included.
    pub fn keys(self) -> impl Iterator<Item = Key> {
        Key::on_layout(self.keyboard_layout())
    }
}

/// The model by its short name ([`Model::name`]), ignoring case: "48sx",
/// "48gx", "38g", "49g", "39g", "40g", "42s", "27s", "17bii", "17b", "28s", "19bii". Every host parses model
/// names here.
impl FromStr for Model {
    type Err = Error;

    fn from_str(name: &str) -> Result<Self, Error> {
        Model::ALL
            .into_iter()
            .find(|m| m.name().eq_ignore_ascii_case(name))
            .ok_or_else(|| Error::UnknownModel {
                name: name.to_string(),
            })
    }
}

