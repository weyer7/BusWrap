# BusWrap

BusWrap is a collection of Python utilities and Verilog macros for developing memory-mapped IP. The wrapper generator creates APB, AHB-Lite, or Wishbone bus interfaces from an IP description written in YAML or JSON. It can also generate a starter testbench, a C register header, and Markdown documentation.

The generator connects the bus interface to the wrapped IP, creates register storage and read/write datapaths, and optionally generates interrupt, FIFO, synchronizer, and clock-gating logic.

## Contents

- [Requirements](#requirements)
- [IP wrapper generator](#ip-wrapper-generator)
- [Typical workflow](#typical-workflow)
- [YAML/JSON IP definition](#yamljson-ip-definition)
  - [General information](#general-information)
  - [Parameters](#parameters)
  - [IP ports](#ip-ports)
  - [External interfaces](#external-interfaces)
  - [Clock and reset](#clock-and-reset)
  - [Power pins](#power-pins)
  - [Registers](#registers)
  - [Register access modes](#register-access-modes)
  - [Register fields](#register-fields)
  - [FIFO definitions](#fifo-definitions)
  - [Interrupt flags](#interrupt-flags)
- [YAML template generator](#yaml-template-generator)
- [Validation and limitations](#validation-and-limitations)

## Requirements

- Python 3.8 or newer.
- PyYAML for YAML input: `python3 -m pip install pyyaml`.
- JSON input uses the Python standard library.

The generated RTL expects the corresponding BusWrap macro header to be available in the project:
`wb_wrapper.vh`, `apb_wrapper.vh`, or `ahbl_wrapper.vh`. Clock gating additionally requires the EF utility gating-cell implementation and the appropriate technology-specific configuration.

## IP wrapper generator

The generator accepts an IP description in YAML or JSON:

```sh
python3 bus_wrap.py IP.yml -wb
```

The script name in this repository may be `bus_wrap.py` or `wrapgen_improved.py`, depending on which version is installed. Substitute the actual filename in the commands below.

### Command-line options

Exactly one bus option is required when generating RTL or a testbench.

| Option | Description |
|---|---|
| `-wb` | Generate a Wishbone wrapper. |
| `-apb` | Generate an APB wrapper. |
| `-ahbl` | Generate an AHB-Lite wrapper. |
| `-tb` | Generate a starter Verilog testbench for the selected bus. |
| `-ch` | Generate a C header containing register definitions. No bus selection is required. |
| `-md` | Generate Markdown documentation. No bus selection is required. |
| `-dft` | Enable DFT wrapper behavior. Applies only to RTL wrapper generation. |
| `-o FILE`, `--output FILE` | Write output to a file instead of standard output. |
| `--check` | Validate the configuration without generating output. Bus selection is optional. |
| `--debug` | Print a traceback for an unexpected generator error. |

Examples:

```sh
# Generate a Wishbone wrapper to standard output
python3 bus_wrap.py IP.yml -wb

# Generate APB and AHB-Lite wrappers to files
python3 bus_wrap.py IP.yml -apb -o IP_APB.v
python3 bus_wrap.py IP.yml -ahbl -o IP_AHBL.v

# Generate a DFT-capable Wishbone wrapper
python3 bus_wrap.py IP.yml -wb -dft -o IP_WB_DFT.v

# Generate a testbench, C header, and Markdown documentation
python3 bus_wrap.py IP.yml -wb -tb -o IP_WB_tb.v
python3 bus_wrap.py IP.yml -ch -o IP_regs.h
python3 bus_wrap.py IP.yml -md -o IP.md

# Validate the configuration before generating RTL
python3 bus_wrap.py IP.yml --check
```

## Typical workflow

1. Describe the IP in YAML or JSON. The sections below describe the supported properties.
2. Optionally use `v2yaml.py` to create a starting template from the Verilog module declaration.
3. Validate the description:

   ```sh
   python3 bus_wrap.py IP.yml --check
   ```

4. Generate the bus wrapper:

   ```sh
   python3 bus_wrap.py IP.yml -wb -o IP_WB.v
   ```

5. Generate a starter testbench:

   ```sh
   python3 bus_wrap.py IP.yml -wb -tb -o IP_WB_tb.v
   ```

6. Generate the firmware register header:

   ```sh
   python3 bus_wrap.py IP.yml -ch -o IP_regs.h
   ```

7. Generate IP documentation:

   ```sh
   python3 bus_wrap.py IP.yml -md -o IP.md
   ```

The generator writes to standard output if `-o` is omitted, so shell redirection is also supported.

## YAML/JSON IP definition

The configuration root is a mapping containing the IP metadata and any applicable interface, register, FIFO, and interrupt descriptions.

> **Terminology:** `port` means a port on the IP being wrapped. An `external_interface` entry describes a wrapper-level port that is connected to a port on the wrapped IP.

### General information

The `info` mapping describes the IP. Only `info.name` is required by the generator; the other fields are descriptive metadata. `bus_aw`, `irq_reg_offset`, and `fifo_reg_offset` affect generated address definitions.

```yaml
info:
  name: MS_GPIO
  description: "An 8-bit bidirectional GPIO with synchronizers and edge detectors."
  repo: "github.com/example/MS_GPIO"
  owner: "Example Organization"
  license: "Apache-2.0"
  author: "IP Author"
  email: "author@example.com"
  version: "v1.0.0"
  date: "2026-01-01"
  category: digital
  tags:
    - peripheral
    - GPIO
  bus:
    - wb
    - apb
  type: soft
  status: verified

  # Optional bus/address configuration
  bus_aw: 16
  irq_reg_offset: 0xFF00
  fifo_reg_offset: 0xFE00
```

| Property | Meaning | Default |
|---|---|---|
| `name` | Wrapped Verilog module name and generated wrapper-name prefix. | Required |
| `description`, `repo`, `owner`, `license`, `author`, `email`, `version`, `date`, `category`, `tags`, `bus`, `type`, `status` | Descriptive metadata. | Optional |
| `bus_aw` | Bus address width in bits. Valid range is 1–32. | `16` |
| `irq_reg_offset` | Base address of the generated interrupt-register block. | `0xFF00` |
| `fifo_reg_offset` | Base address of the generated FIFO status/control-register block. | `0xFE00` |

Offsets must be non-negative and 32-bit aligned. The generated interrupt and FIFO register windows must fit within the selected bus address width and must not overlap user registers.

### Parameters

Use `parameters` to describe Verilog parameters on the wrapped IP. A parameter name can also be used as a port width, register size, or field width. The generator uses the integer default to validate widths.

```yaml
parameters:
  - name: DATA_WIDTH
    default: 32
  - name: FIFO_ADDR_WIDTH
    default: 4
```

For example, a port can use a parameter as its width:

```yaml
ports:
  - name: data_out
    direction: output
    width: DATA_WIDTH
    description: Output data
```

Parameter defaults used as widths must be integers.

### IP ports

List the wrapped IP's ordinary ports under `ports`. Do not list the clock, reset, or wrapper-level external-interface ports here.

```yaml
ports:
  - name: data_in
    width: 8
    direction: input
    description: Input data

  - name: data_out
    width: 8
    direction: output
    description: Output data

  - name: valid
    width: 1
    direction: output
    description: Data-valid indication
```

Supported directions are `input`, `output`, and `inout`, from the perspective of the wrapped IP.

Register signal directions are checked against this declaration:
- A register `read_port` must refer to an IP output.
- A register `write_port` must refer to an IP input.

Signal expressions may use a simple constant part-select, such as `data_out[7:0]`.

### External interfaces

An `external_interface` entry creates a port on the generated wrapper and connects it to the named port on the wrapped IP. This is typically used for signals that pass through the wrapper to pads, pins, or another subsystem.

```yaml
external_interface:
  - name: gpio_in
    port: gpio_in
    direction: input
    width: 8
    description: GPIO input pins

  - name: gpio_out
    port: gpio_out
    direction: output
    width: 8
    description: GPIO output pins

  - name: gpio_oeb
    port: gpio_oeb
    direction: output
    width: 8
    description: GPIO output enables
```

The `name` is the wrapper-side signal name. The `port` is the corresponding port name on the wrapped IP. The `direction` and `width` describe the wrapper-side signal.

#### Input synchronizers

Set `sync: true` on an input external interface to insert a two-stage synchronizer clocked by the bus clock and reset by the configured bus reset.

```yaml
external_interface:
  - name: async_event
    port: async_event
    direction: input
    width: 1
    sync: true
    description: Asynchronous event input
```

Synchronizers are supported only for input external interfaces. The synchronizer output, rather than the raw wrapper input, is connected to the wrapped IP.

### Clock and reset

The clock and reset are specified separately from `ports`:

```yaml
clock:
  name: clk
  gated: false

reset:
  name: rst_n
  level: 0
```

- `clock.name` is the clock port name on the wrapped IP.
- `clock.gated` enables optional clock gating. It defaults to `false`; accepted boolean forms include YAML `true`/`false` and `yes`/`no`.
- `reset.name` is the reset port name on the wrapped IP.
- `reset.level` specifies the active reset level: `0` for active-low and `1` for active-high.

#### Optional clock gating

Clock gating is disabled by default. When disabled, the wrapped IP clock is connected directly to the selected bus clock. No gating cell, `GCLK` register, or GCLK read path is generated.

To enable clock gating:

```yaml
clock:
  name: clk
  gated: true
```

When enabled, the generator adds a `GCLK` register at `irq_reg_offset + 0x10` and instantiates `ef_util_gating_cell`. In DFT mode, asserting `sc_testmode` forces the gated clock on.

Clock gating requires the EF utility gating-cell implementation and the appropriate technology-specific configuration in the RTL build.

### Power pins

Power-pin forwarding is configured using a root-level `power` mapping:

```yaml
power:
  supply: vccd1
  ground: vssd1
```

These names are used for:
1. The wrapper's `inout` power-pin declarations under `USE_POWER_PINS`.
2. The power-pin connections on `instance_to_wrap`, under `USE_POWER_PINS`.
3. The clock-gating cell's power connections, if clock gating is enabled.

The wrapped IP must expose ports with these exact names when `USE_POWER_PINS` is defined. Do not also declare these special power pins under `ports` or `external_interface`.

For backward compatibility, if `power` is omitted, the wrapper declares the legacy `VPWR` and `VGND` wrapper pins under `USE_POWER_PINS`, but does **not** forward them to the wrapped IP instance. Add the `power` mapping when the wrapped IP itself has explicit power pins.

### Registers

Each entry under `registers` describes a 32-bit-addressed memory-mapped register. `size` is the register data width, from 1 to 32 bits. `offset` is a byte address and must be non-negative and 4-byte aligned. `mode` determines the access behavior.

```yaml
registers:
  - name: CAPTURE
    size: 16
    mode: r
    offset: 0x00
    read_port: capture_data
    description: Captured input value

  - name: CONTROL
    size: 2
    mode: w
    offset: 0x04
    fields:
      - name: TIMER_ENABLE
        bit_offset: 0
        bit_width: 1
        write_port: timer_enable
        description: Enable the timer
      - name: COUNTER_ENABLE
        bit_offset: 1
        bit_width: 1
        write_port: counter_enable
        description: Enable the counter
```

Other commonly used register properties:

| Property | Meaning |
|---|---|
| `name` | Register name. Used to generate the register storage and address constant. |
| `size` | Register width in bits, 1–32, or a parameter name resolving to such a width. |
| `mode` | One of `r`, `w`, or `rw`. |
| `offset` | Byte offset from the bus address base. Must be 4-byte aligned. |
| `fields` | Optional list of field definitions. |
| `read_port` | IP output signal supplying the value read from the register. |
| `write_port` | IP input signal driven by the value written to the register. |
| `fifo` | Marks a register as the data-access register for a FIFO. |
| `init` | Initial value passed to the generated register macro; defaults to `0`. |
| `auto_clear` | For write-only registers, clear written bits after the write. |
| `byte_access` | Enables the byte-write register macro for a 32-bit APB register. |
| `bit_access` | Reserved/not implemented; it does not currently enable bit-level access. |
| `description` | Documentation text. |

### Register access modes

#### Read-only: `mode: r`

A read-only register reflects a value produced by the wrapped IP. It does not store bus write data.

Use either a register-level `read_port` for a single signal, or `fields` to assemble the register from multiple signals.

```yaml
registers:
  - name: STATUS
    size: 8
    mode: r
    offset: 0x00
    read_port: status
    description: Current status
```

Equivalent field-based example:

```yaml
registers:
  - name: STATUS
    size: 8
    mode: r
    offset: 0x00
    fields:
      - name: READY
        bit_offset: 0
        bit_width: 1
        read_port: ready
      - name: ERROR
        bit_offset: 1
        bit_width: 1
        read_port: error
```

Unspecified bits in a field-based read-only register are tied to zero in the generated RTL.

#### Write-only: `mode: w`

A write-only register stores bus write data and drives the wrapped IP through `write_port` signals. Reading a write-only register returns the last value written.

```yaml
registers:
  - name: CONTROL
    size: 8
    mode: w
    offset: 0x04
    write_port: control
    description: Control value
```

Equivalent field-based example:

```yaml
registers:
  - name: CONTROL
    size: 8
    mode: w
    offset: 0x04
    fields:
      - name: ENABLE
        bit_offset: 0
        bit_width: 1
        write_port: enable
      - name: MODE
        bit_offset: 1
        bit_width: 2
        write_port: mode
```

#### Read/write with separate read and write signals: `mode: rw`

An `rw` register stores bus write data and drives the IP through its write signal, but reads from a separate IP output signal. This is useful for GPIO data registers, scratch registers, and similar cases where the value read differs from the value most recently written.

For a register without fields, define both `read_port` and `write_port`:

```yaml
registers:
  - name: GPIO_DATA
    size: 8
    mode: rw
    offset: 0x08
    read_port: gpio_input
    write_port: gpio_output
    description: Read input pins; write output pins
```

Or define a complete set of fields. Every bit must be covered exactly once:

```yaml
registers:
  - name: DFT_REG
    size: 32
    mode: rw
    offset: 0x04
    fields:
      - name: DATA
        bit_offset: 0
        bit_width: 32
        read_port: dft_rdata
        write_port: dft_wdata
    description: DFT scratch register
```

For `rw` field-based registers, fields must cover the entire register without gaps or overlaps. Each field needs both `read_port` and `write_port`.

### Register fields

Fields divide a register into named bit ranges. Each field has:

```yaml
- name: FIELD_NAME
  bit_offset: 0
  bit_width: 1
  read_port: field_value
  write_port: field_control
  description: Field description
```

- `name`: field name.
- `bit_offset`: least-significant bit position.
- `bit_width`: field width, or a parameter name.
- `read_port`: required for fields in `r` and `rw` registers; must connect to an IP output.
- `write_port`: required for fields in `w` and `rw` registers; must connect to an IP input.
- `description`: optional documentation.

Fields may not overlap or extend beyond the parent register. For `r` and `w`, gaps are permitted; for `rw`, the fields must cover every bit.

#### Auto-clear fields

`auto_clear: true` is supported for write-only (`w`) registers. The selected bits are cleared after the bus write, making this useful for pulse-style control signals.

```yaml
registers:
  - name: COMMAND
    size: 8
    mode: w
    offset: 0x0C
    fields:
      - name: START
        bit_offset: 0
        bit_width: 1
        write_port: start
        auto_clear: true
      - name: MODE
        bit_offset: 1
        bit_width: 2
        write_port: mode
```

You may instead put `auto_clear: true` at the register level to clear the entire write-only register after a write. Do not combine register-level `auto_clear` with fields, or register-level and field-level auto-clear in the same register. Auto-clear is not supported for `r` or `rw` registers.

#### APB byte access

`byte_access: true` selects the byte-write register macro for a 32-bit APB register:

```yaml
registers:
  - name: BYTE_WRITABLE
    size: 32
    mode: w
    offset: 0x10
    write_port: byte_data
    byte_access: true
```

This option is supported only for 32-bit APB registers. It is distinct from `bit_access`, which is not implemented.

### FIFO definitions

Use `fifos` for an IP with an internal data FIFO. A FIFO description identifies its data register, data/control ports, and status/control ports. The `register` property must refer to a register declared with `fifo: true`.

```yaml
registers:
  - name: RX_DATA
    size: DATA_WIDTH
    mode: r
    fifo: true
    offset: 0x20
    description: Read data from receive FIFO

  - name: TX_DATA
    size: DATA_WIDTH
    mode: w
    fifo: true
    offset: 0x24
    description: Write data to transmit FIFO

fifos:
  - name: RX_FIFO
    type: read
    width: DATA_WIDTH
    address_width: FIFO_ADDR_WIDTH
    register: RX_DATA
    data_port: rx_data
    control_port: rx_read
    level_port: rx_level
    threshold_port: rx_threshold
    flush_port: rx_flush

  - name: TX_FIFO
    type: write
    width: DATA_WIDTH
    address_width: FIFO_ADDR_WIDTH
    register: TX_DATA
    data_port: tx_data
    control_port: tx_write
    level_port: tx_level
    threshold_port: tx_threshold
    flush_port: tx_flush
```

Required FIFO properties:

| Property | Meaning |
|---|---|
| `name` | FIFO name. |
| `type` | `read` for a receive FIFO, or `write` for a transmit FIFO. |
| `width` | Descriptive FIFO data width; the data register width must match the `data_port` width. |
| `address_width` | Address width/depth exponent. The FIFO depth is \(2^{address\_width}\) words. |
| `register` | Name of the corresponding register marked `fifo: true`. |
| `data_port` | IP data output for `read` FIFOs; IP data input for `write` FIFOs. |
| `control_port` | One-bit IP input used as the FIFO read or write strobe. |
| `level_port` | IP output reporting FIFO occupancy; width must equal `address_width`. |
| `threshold_port` | IP input for the FIFO threshold; width must equal `address_width`. |
| `flush_port` | One-bit IP input used to flush the FIFO. |

The FIFO register's mode must match its type: `r` for `type: read`, `w` for `type: write`. The FIFO data register is accessed through the bus wrapper's FIFO control logic rather than ordinary register storage.

For each FIFO, the generator creates three additional registers:

| Generated register | Access | Function |
|---|---|---|
| `<FIFO>_LEVEL` | `r` | Current FIFO occupancy. |
| `<FIFO>_THRESHOLD` | `w` | FIFO interrupt threshold. |
| `<FIFO>_FLUSH` | `w` | Write to flush the FIFO; this register auto-clears. |

These generated registers use the configured `info.fifo_reg_offset` base. Each FIFO occupies a 0x10-byte slot in that register window.

### Interrupt flags

Use `flags` to describe IP output signals that indicate events. The generator creates interrupt status and control registers.

```yaml
flags:
  - name: RX_DONE
    port: rx_done
    description: Receive operation completed

  - name: TX_DONE
    port: tx_done
    description: Transmit operation completed
```

Each flag's `port` must be declared under `ports` as an IP output. The total width of all flags may not exceed 32 bits.

The generator creates the following registers at the `info.irq_reg_offset` base:

| Register | Offset from IRQ base | Access | Function |
|---|---:|---|---|
| `IM` | `+0x00` | `rw` | Interrupt mask. A set bit enables the corresponding interrupt. |
| `MIS` | `+0x04` | `r` | Masked interrupt status (`RIS & IM`). |
| `RIS` | `+0x08` | `r` | Sticky raw interrupt status, before masking. |
| `IC` | `+0x0C` | `w` | Write-one-to-clear interrupt flags. |

The wrapper's `IRQ` output is asserted when any bit in `MIS` is set. The generated `IC` register is write-only and is not included in the read-data mux.

If clock gating is enabled, the `GCLK` register is placed at `irq_reg_offset + 0x10`. Reserve this address range when selecting user register offsets.

## YAML template generator

`v2yaml.py` generates a starting YAML description from a Verilog RTL source file and module name:

```sh
python3 v2yaml.py IP.v module_name
```

The generated file is a template. Review and complete the register mappings, clock/reset definitions, external interfaces, and any FIFO/interrupt descriptions before using it to generate a wrapper.

## Validation and limitations

Run `--check` before generating RTL. The generator validates, among other things:

- Required top-level metadata and clock/reset definitions.
- Verilog identifiers, duplicate names, and port-name collisions.
- Parameterized widths and port directions.
- Register modes, offsets, field bounds, overlaps, and signal mappings.
- `rw` field coverage.
- FIFO register mappings, signal directions, and widths.
- Interrupt flag sources and the 32-bit interrupt-register limit.
- Reserved address windows and bus address-space bounds.
- Power-pin names and collisions.

Important current limitations:

- `bit_access` is not implemented.
- `byte_access` is supported only for 32-bit APB write-only registers.
- External-interface synchronizers are fixed at two stages and are supported only on inputs.
- The generated RTL depends on the project's BusWrap macro headers and their macro semantics.
- Clock gating depends on the EF utility gating cell and technology-specific build setup.
- The generator does not replace RTL simulation, lint, synthesis, timing analysis, or integration testing.

Run the focused regression tests (if the accompanying test file is present) with:

```sh
python3 -m unittest -v test_wrapgen_improved.py
```
