"""
	Copyright 2024 Efabless Corp.

   Author: Mohamed Shalan (mshalan@efabless.com)
  
   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at:


   http://www.apache.org/licenses/LICENSE-2.0


   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.
"""
"""
   An automatic wrapper generator for the AMBA Advanced Peripherals Bus (APB) 
   and the Advanced High Performance Bus (AHB) Lite, as well as the Wishbone bus.
   The input is a yaml/json file that contains the IP definition.
"""


import sys
import re
import json
import argparse
from pathlib import Path
from contextlib import redirect_stdout

try:
    import yaml
except ImportError as exc:  # pragma: no cover - depends on local environment
    raise SystemExit("PyYAML is required. Install it with: python -m pip install pyyaml") from exc

IP = None

# Generator configuration. These are reset from the input file for each run.
BUS_AW = 16
INT_REG_OFF = 0xFF00
FIFO_REG_OFF = 0xFE00
CLK_GATE_OFF = INT_REG_OFF + 0x10
IC_OFF = 0x0C + INT_REG_OFF
RIS_OFF = 0x08 + INT_REG_OFF
IM_OFF = 0x00 + INT_REG_OFF
MIS_OFF = 0x04 + INT_REG_OFF
FLUSH_OFF = 0x8 + FIFO_REG_OFF
THRESHOLD_OFF = 0x4 + FIFO_REG_OFF
LEVEL_OFF = 0x0 + FIFO_REG_OFF

_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


class ConfigError(ValueError):
    """A user-facing configuration or generation error."""


def _error(message):
    raise ConfigError(message)


def _identifier(value, where):
    if not isinstance(value, str) or not _IDENTIFIER_RE.match(value):
        _error(f"{where}: expected a valid Verilog identifier, got {value!r}.")
    return value


def _clock_gated():
    clock = IP.get("clock", {})
    if clock is None:
        return False
    if not isinstance(clock, dict):
        _error("clock must be a mapping with name, reset-independent settings, and optional gated.")
    value = clock.get("gated", False)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ("yes", "true", "1", "on"):
            return True
        if normalized in ("no", "false", "0", "off", ""):
            return False
    _error("clock.gated must be a boolean or one of yes/no, true/false, 1/0.")


def _power_pins():
    """Return wrapper power-pin names; retain the legacy VPWR/VGND defaults."""
    power = IP.get("power")
    if power is None:
        return {"supply": "VPWR", "ground": "VGND"}
    if not isinstance(power, dict):
        _error("power must be a mapping with 'supply' and 'ground' names.")
    missing = [key for key in ("supply", "ground") if key not in power]
    if missing:
        _error("power is missing required key(s): " + ", ".join(missing))
    return {
        "supply": _identifier(power["supply"], "power.supply"),
        "ground": _identifier(power["ground"], "power.ground"),
    }


def _explicit_power_pins():
    return "power" in IP and IP["power"] is not None


def _boolean_setting(value, where):
    """Accept YAML booleans and the legacy integer 0/1 representation."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    _error(f"{where} must be true/false (or 1/0).")


def _param_default(value, where):
    if isinstance(value, bool):
        _error(f"{where}: boolean is not a valid width.")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        for param in IP.get("parameters", []):
            if param.get("name") == value:
                default = param.get("default")
                if isinstance(default, int) and not isinstance(default, bool):
                    return default
                _error(f"{where}: parameter {value!r} must have an integer default to validate its width.")
        _error(f"{where}: unknown width parameter {value!r}.")
    _error(f"{where}: expected a positive integer or parameter name, got {value!r}.")


def _sv_width(value):
    return str(value)


def _sv_range_msb(width, lsb):
    if isinstance(width, int):
        return str(lsb + width - 1)
    return f"({width} + {lsb} - 1)"


def _is_fifo_register(reg):
    value = reg.get("fifo", False)
    return value is True or (isinstance(value, str) and value.strip().lower() in ("yes", "true", "1"))


def _port_width(name):
    for port in IP.get("ports", []):
        if port.get("name") == name:
            return _param_default(port.get("width"), f"ports.{name}.width")
    return -1

# Configurations to be loaded from a configuration file
BUS_AW          = 16
INT_REG_OFF     = 0xFF00
FIFO_REG_OFF    = 0xFE00
BIT_BAND_OFF    = 0xE000
BYTE_BAND_OFF   = 0xD000
CLK_GATE_OFF    = INT_REG_OFF + 0x10

# Interrupt registers offsets
IC_OFF          = 0x0C + INT_REG_OFF
RIS_OFF         = 0x08 + INT_REG_OFF
IM_OFF          = 0x00 + INT_REG_OFF
MIS_OFF         = 0x04 + INT_REG_OFF

# FIFO register offsets
FLUSH_OFF       = 0x8 + FIFO_REG_OFF
THRESHOLD_OFF   = 0x4 + FIFO_REG_OFF
LEVEL_OFF       = 0x0 + FIFO_REG_OFF

def print_license():
    """Emit a compact, accurate license header from optional IP metadata."""
    info = IP.get("info", {})
    year = "2024"
    date = info.get("date")
    if isinstance(date, str) and date:
        parts = date.split("-")
        year = parts[-1] if len(parts[-1]) == 4 else parts[0]
    owner = info.get("owner", "the copyright holder")
    author = info.get("author", "")
    email = info.get("email", "")
    license_value = str(info.get("license", "not specified")).strip()
    normalized = license_value.upper().replace("_", "-")

    spdx = None
    if "APACHE" in normalized and "2" in normalized:
        spdx = "Apache-2.0"
    elif normalized == "MIT" or normalized.startswith("MIT "):
        spdx = "MIT"
    elif "BSD-3" in normalized or "BSD 3" in normalized:
        spdx = "BSD-3-Clause"
    elif "BSD-2" in normalized or "BSD 2" in normalized:
        spdx = "BSD-2-Clause"
    elif "GPL-3" in normalized or "GPL 3" in normalized:
        spdx = "GPL-3.0-only"
    elif "GPL-2" in normalized or "GPL 2" in normalized:
        spdx = "GPL-2.0-only"

    print("/*")
    print(f" * Copyright {year} {owner}")
    if author:
        print(f" * Author: {author}" + (f" ({email})" if email else ""))
    if spdx:
        print(f" * SPDX-License-Identifier: {spdx}")
        if spdx == "Apache-2.0":
            print(" * See https://www.apache.org/licenses/LICENSE-2.0 for the license text.")
        elif spdx == "MIT":
            print(" * See https://opensource.org/license/mit for the license text.")
    else:
        print(f" * License: {license_value} (refer to the project's LICENSE file for exact terms).")
    print(" */\n")

def print_header(bus_type):
   """
   Print the header of the generated file.
   """
   print(f"/* THIS FILE IS GENERATED, DO NOT EDIT */\n")
   print(f"`timescale\t\t\t1ns/1ps")
   print(f"`default_nettype\tnone\n")
   print(f"`define\t\t\t\t{bus_type}_AW\t\t{BUS_AW}\n")
   print(f"`include\t\t\t\"{bus_type.lower()}_wrapper.vh\"\n")  


def print_module_header(bus_type, is_dft=False):
    """Emit the wrapper module declaration, including optional named power pins."""
    name = IP["info"]["name"]
    params = IP.get("parameters", [])
    if params:
        print(f"module {name}_{bus_type} #(")
        for index, param in enumerate(params):
            comma = "," if index != len(params) - 1 else ""
            print(f"    parameter {param['name']} = {param['default']}{comma}")
        print(") (")
    else:
        print(f"module {name}_{bus_type} (")

    power = _power_pins()
    print("`ifdef USE_POWER_PINS")
    print(f"    inout wire {power['supply']},")
    print(f"    inout wire {power['ground']},")
    print("`endif")
    if is_dft:
        print("    input wire sc_testmode,")
    print(f"    `{bus_type}_SLAVE_PORTS", end="")

    interfaces = IP.get("external_interface", [])
    if interfaces:
        print(",")
        for index, interface in enumerate(interfaces):
            width = interface["width"]
            comma = "," if index != len(interfaces) - 1 else ""
            print(f"    {interface['direction']} wire [{width}-1:0] {interface['name']}{comma}")
    else:
        print()
    print(");\n")

def print_wires(bus_type, is_dft=False):
    """Emit internal wires, clock/reset adaptation, and optional clock gating."""
    bus_clocks = {"APB": ("PCLK", "PRESETn"), "AHBL": ("HCLK", "HRESETn"), "WB": ("clk_i", "(~rst_i)")}
    if bus_type not in bus_clocks:
        _error(f"Unsupported bus type {bus_type!r}.")
    clk_net, rst_net = bus_clocks[bus_type]

    if _clock_gated():
        power = _power_pins()
        enable = "GCLK_REG[0]" if not is_dft else "(sc_testmode ? 1'b1 : GCLK_REG[0])"
        print("    reg [0:0] GCLK_REG;")
        print("    wire clk_g;")
        print(f"    wire clk_gated_en = {enable};")
        print("    ef_util_gating_cell clk_gate_cell(")
        print("`ifdef USE_POWER_PINS")
        print(f"        .vpwr({power['supply']}),")
        print(f"        .vgnd({power['ground']}),")
        print("`endif")
        print(f"        .clk({clk_net}),")
        print("        .clk_en(clk_gated_en),")
        print("        .clk_o(clk_g)")
        print("    );")
        print(f"    wire {IP['clock']['name']} = clk_g;\n")
    else:
        print(f"    wire {IP['clock']['name']} = {clk_net};\n")

    reset_level = IP["reset"]["level"]
    reset_expr = rst_net if reset_level == 0 else f"~{rst_net}"
    print(f"    wire {IP['reset']['name']} = {reset_expr};\n")
    print(f"    `{bus_type}_CTRL_SIGNALS\n")
    for port in IP.get("ports", []):
        print(f"    wire [{port['width']}-1:0] {port['name']};")
    print()

def print_instance_to_wrap(bus_type):
    """Emit optional synchronizers and the wrapped IP instance."""
    for interface in IP.get("external_interface", []):
        if interface.get("sync", False):
            print_synchronizer(bus_type, interface["name"], interface["port"], interface["width"], 2)

    params = IP.get("parameters", [])
    if params:
        print(f"    {IP['info']['name']} #(")
        for index, param in enumerate(params):
            comma = "," if index != len(params) - 1 else ""
            print(f"        .{param['name']}({param['name']}){comma}")
        print("    ) instance_to_wrap (")
    else:
        print(f"    {IP['info']['name']} instance_to_wrap (")

    connections = [
        (IP["clock"]["name"], IP["clock"]["name"]),
        (IP["reset"]["name"], IP["reset"]["name"]),
    ]
    connections.extend((port["name"], port["name"]) for port in IP.get("ports", []))
    for interface in IP.get("external_interface", []):
        signal = f"_{interface['port']}_w_" if interface.get("sync", False) else interface["name"]
        connections.append((interface["port"], signal))

    # Power forwarding is opt-in to avoid adding unexpected pins to legacy IPs.
    if _explicit_power_pins():
        # Keep the final ordinary connection comma inside the same preprocessor
        # branch as the power connections; otherwise the non-power build would
        # contain a dangling comma when USE_POWER_PINS is undefined.
        for port_name, signal_name in connections[:-1]:
            print(f"        .{port_name}({signal_name}),")
        last_port, last_signal = connections[-1]
        power = _power_pins()
        print("`ifdef USE_POWER_PINS")
        print(f"        .{last_port}({last_signal}),")
        print(f"        .{power['supply']}({power['supply']}),")
        print(f"        .{power['ground']}({power['ground']})")
        print("`else")
        print(f"        .{last_port}({last_signal})")
        print("`endif")
    else:
        for index, (port_name, signal_name) in enumerate(connections):
            comma = "," if index != len(connections) - 1 else ""
            print(f"        .{port_name}({signal_name}){comma}")
    print("    );\n")

def print_synchronizer(bus_type, name, port, width, stages):
    """Emit a resettable input synchronizer in the bus clock domain."""
    clock_reset = {"AHBL": ("HCLK", "HRESETn", 0), "APB": ("PCLK", "PRESETn", 0), "WB": ("clk_i", "rst_i", 1)}
    if bus_type not in clock_reset:
        _error(f"Cannot generate synchronizer for bus type {bus_type!r}.")
    clk, rst, reset_polarity = clock_reset[bus_type]
    reset_edge = "posedge" if reset_polarity else "negedge"
    print(f"    reg [{width}-1:0] _{name}_reg_ [{stages-1}:0];")
    print(f"    wire [{width}-1:0] _{port}_w_ = _{name}_reg_[{stages-1}];")
    print(f"    always @(posedge {clk} or {reset_edge} {rst}) begin")
    print(f"        if ({rst} == 1'b{reset_polarity}) begin")
    for index in range(stages):
        print(f"            _{name}_reg_[{index}] <= {{{width}{{1'b0}}}};")
    print("        end else begin")
    print(f"            _{name}_reg_[0] <= {name};")
    for index in range(stages - 1):
        print(f"            _{name}_reg_[{index + 1}] <= _{name}_reg_[{index}];")
    print("        end")
    print("    end\n")

def print_registers(bus_type):
    """Emit register storage and read/write datapath connections."""
    for reg in IP.get("registers", []):
        name = reg["name"]
        size = reg["size"]
        mode = reg["mode"]
        size_int = _param_default(size, f"registers.{name}.size")
        size_expr = _sv_width(size)
        fifo_reg = _is_fifo_register(reg)
        fields = reg.get("fields", [])
        byte_access = bool(reg.get("byte_access", False))
        if fifo_reg:
            if "r" in mode:
                print(f"    wire [{size_expr}-1:0] {name}_WIRE;")
            print()
            continue
        if byte_access and (size_int != 32 or bus_type != "APB"):
            _error(f"registers.{name}.byte_access is supported only for 32-bit APB registers.")

        if mode == "rw":
            print(f"    reg [{size_expr}-1:0] {name}_REG;")
            print(f"    wire [{size_expr}-1:0] {name}_WIRE;")
            if fields:
                for field in fields:
                    width = field["bit_width"]
                    msb = _sv_range_msb(width, field["bit_offset"])
                    print(f"    assign {name}_WIRE[{msb}:{field['bit_offset']}] = {field['read_port']};")
                    print(f"    assign {field['write_port']} = {name}_REG[{msb}:{field['bit_offset']}];")
            else:
                print(f"    assign {name}_WIRE = {reg['read_port']};")
                print(f"    assign {reg['write_port']} = {name}_REG;")
            init = reg.get("init", 0)
            print(f"    `{bus_type}_REG({name}_REG, {init}, {size_expr})")

        elif mode == "w":
            print(f"    reg [{size_expr}-1:0] {name}_REG;")
            auto_clear_mask = ((1 << size_int) - 1) if reg.get("auto_clear", False) else 0
            if reg.get("auto_clear", False) and fields:
                _error(f"registers.{name}: use auto_clear on individual fields or on the whole register, not both.")
            if fields:
                for field in fields:
                    width_int = _param_default(field["bit_width"], f"registers.{name}.fields.{field['name']}.bit_width")
                    msb = _sv_range_msb(field["bit_width"], field["bit_offset"])
                    print(f"    assign {field['write_port']} = {name}_REG[{msb}:{field['bit_offset']}];")
                    if field.get("auto_clear", False):
                        auto_clear_mask |= ((1 << width_int) - 1) << field["bit_offset"]
            else:
                print(f"    assign {reg['write_port']} = {name}_REG;")
            init = reg.get("init", 0)
            if auto_clear_mask:
                preserve_mask = ((1 << size_int) - 1) & ~auto_clear_mask
                mask_literal = f"{size_expr}'h{preserve_mask:x}"
                print(f"    `{bus_type}_REG_AC({name}_REG, {init}, {size_expr}, {mask_literal})")
            elif byte_access:
                print(f"    `{bus_type}_REG_BYTE({name}_REG, {init}, {size_expr})")
            else:
                print(f"    `{bus_type}_REG({name}_REG, {init}, {size_expr})")

        elif mode == "r":
            if not fifo_reg:
                print(f"    wire [{size_expr}-1:0] {name}_WIRE;")
            else:
                print(f"    wire [{size_expr}-1:0] {name}_WIRE;")
            if fields:
                assigned = [False] * size_int
                for field in fields:
                    width_int = _param_default(field["bit_width"], f"registers.{name}.fields.{field['name']}.bit_width")
                    msb = _sv_range_msb(field["bit_width"], field["bit_offset"])
                    print(f"    assign {name}_WIRE[{msb}:{field['bit_offset']}] = {field['read_port']};")
                    for bit in range(field["bit_offset"], field["bit_offset"] + width_int):
                        assigned[bit] = True
                bit = 0
                while bit < size_int:
                    if assigned[bit]:
                        bit += 1
                        continue
                    low = bit
                    while bit + 1 < size_int and not assigned[bit + 1]:
                        bit += 1
                    print(f"    assign {name}_WIRE[{bit}:{low}] = '0;")
                    bit += 1
            else:
                print(f"    assign {name}_WIRE = {reg['read_port']};")
        print()

def get_port_width(port):
    """Return a declared port width, resolving integer parameter defaults."""
    width = _port_width(port)
    if width < 0:
        return -1
    return width

def get_param_default(param):
    """Return an integer parameter default, or -1 when not found."""
    try:
        return _param_default(param, f"parameter {param!r}")
    except ConfigError:
        return -1

def print_ris_register(bus_type):
    """Emit sticky raw interrupt status logic."""
    print()
    for flag in IP["flags"]:
        width = _port_width(flag["port"])
        if flag["name"] != flag["port"]:
            print(f"    wire [{width-1}:0] {flag['name']} = {flag['port']};")
    print("    integer _i_;")
    print(f"    `{bus_type}_BLOCK(RIS_REG, 0) else begin")
    position = 0
    for flag in IP["flags"]:
        width = _port_width(flag["port"])
        print(f"        for (_i_ = {position}; _i_ < {position + width}; _i_ = _i_ + 1) begin")
        print(f"            if (IC_REG[_i_]) RIS_REG[_i_] <= 1'b0;")
        print(f"            else if ({flag['name']}[_i_ - {position}]) RIS_REG[_i_] <= 1'b1;")
        print("        end")
        position += width
    print("    end\n")

def print_IRQ_registers(bus_type):
    """Emit interrupt registers and their sticky raw-status logic."""
    flag_size = sum(_port_width(flag["port"]) for flag in IP["flags"])
    print(f"    reg [{flag_size-1}:0] IM_REG;")
    print(f"    reg [{flag_size-1}:0] IC_REG;")
    print(f"    reg [{flag_size-1}:0] RIS_REG;\n")
    print(f"    `{bus_type}_MIS_REG({flag_size})")
    print(f"    `{bus_type}_REG(IM_REG, 0, {flag_size})")
    print(f"    `{bus_type}_IC_REG({flag_size})")
    print_ris_register(bus_type)
    print("    assign IRQ = |MIS_REG;\n")

def print_GCLK_register(bus_type):
    """Emit the GCLK register only when clock gating is enabled."""
    if not _clock_gated():
        return
    print(f"    localparam GCLK_REG_OFFSET = `{bus_type}_AW'h{CLK_GATE_OFF:04X};")
    print(f"    `{bus_type}_REG(GCLK_REG, 0, 1)\n")

def print_registers_offsets(bus_type):
    """Emit address constants for user registers and optional IRQ registers."""
    for reg in IP.get("registers", []):
        print(f"    localparam {reg['name']}_REG_OFFSET = `{bus_type}_AW'h{reg['offset']:04X};")
    if IP.get("flags"):
        for name, offset in (("IM", IM_OFF), ("MIS", MIS_OFF), ("RIS", RIS_OFF), ("IC", IC_OFF)):
            print(f"    localparam {name}_REG_OFFSET = `{bus_type}_AW'h{offset:04X};")
    print()

def print_rdata(bus_type):
    """Emit APB/AHBL read mux and ready response."""
    addr = "PADDR" if bus_type == "APB" else "last_HADDR"
    data = "PRDATA" if bus_type == "APB" else "HRDATA"
    entries = []
    for reg in IP.get("registers", []):
        if _is_fifo_register(reg) and "r" not in reg["mode"]:
            continue
        source = f"{reg['name']}_WIRE" if "r" in reg["mode"] else f"{reg['name']}_REG"
        entries.append((f"{addr}[`{bus_type}_AW-1:0] == {reg['name']}_REG_OFFSET", source))
    if IP.get("flags"):
        for name in ("IM", "MIS", "RIS"):
            entries.append((f"{addr}[`{bus_type}_AW-1:0] == {name}_REG_OFFSET", f"{name}_REG"))
    if _clock_gated():
        entries.append((f"{addr}[`{bus_type}_AW-1:0] == GCLK_REG_OFFSET", "GCLK_REG"))

    print(f"    assign {data} =")
    for condition, source in entries:
        print(f"        ({condition}) ? {source} :")
    print("        32'hDEADBEEF;")
    ready = "PREADY" if bus_type == "APB" else "HREADYOUT"
    print(f"    assign {ready} = 1'b1;\n")

def print_wb_dat_o(bus_type):
    """Emit Wishbone read mux and acknowledge generation."""
    entries = []
    for reg in IP.get("registers", []):
        if _is_fifo_register(reg) and "r" not in reg["mode"]:
            continue
        source = f"{reg['name']}_WIRE" if "r" in reg["mode"] else f"{reg['name']}_REG"
        entries.append((f"adr_i[`{bus_type}_AW-1:0] == {reg['name']}_REG_OFFSET", source))
    if IP.get("flags"):
        # IC is write-only (write-one-to-clear), so it is intentionally absent
        # from the read-data mux, matching the APB/AHBL implementation.
        for name in ("IM", "MIS", "RIS"):
            entries.append((f"adr_i[`{bus_type}_AW-1:0] == {name}_REG_OFFSET", f"{name}_REG"))
    if _clock_gated():
        entries.append((f"adr_i[`{bus_type}_AW-1:0] == GCLK_REG_OFFSET", "GCLK_REG"))

    print("    assign dat_o =")
    for condition, source in entries:
        print(f"        ({condition}) ? {source} :")
    print("        32'hDEADBEEF;")
    print("\n    always @(posedge clk_i or posedge rst_i)")
    print("        if (rst_i)")
    print("            ack_o <= 1'b0;")
    print("        else if (wb_valid & ~ack_o)")
    print("            ack_o <= 1'b1;")
    print("        else")
    print("            ack_o <= 1'b0;\n")

def print_fifos(bus_type):
    if "fifos" in IP:
        addr = "adr_i"
        data = "dat_i"
        if bus_type == "APB":
            addr = "PADDR"
            data = "PWDATA"
        elif bus_type == "AHBL":
            addr = "last_HADDR"
            data = "HWDATA"
  
        for f in IP["fifos"]:
            if bus_type == "WB":
                rd = f" ack_o & ({bus_type.lower()}_re & ({addr}[`{bus_type}_AW-1:0] == {f['register']}_REG_OFFSET))"
                wr = f"ack_o & ({bus_type.lower()}_we & ({addr}[`{bus_type}_AW-1:0] == {f['register']}_REG_OFFSET))"
            else:
                rd = f"({bus_type.lower()}_re & ({addr}[`{bus_type}_AW-1:0] == {f['register']}_REG_OFFSET))"
                wr = f"({bus_type.lower()}_we & ({addr}[`{bus_type}_AW-1:0] == {f['register']}_REG_OFFSET))"
            if f['type'] == "write":
                print(f"\tassign\t{f['data_port']} = {data};") #{f['register']}_WIRE;")
                print(f"\tassign\t{f['control_port']} = {wr};")
            else:
                print(f"\tassign\t{f['register']}_WIRE = {f['data_port']};")
                print(f"\tassign\t{f['control_port']} = {rd};")

def print_bus_wrapper(bus_type, is_dft=False):
    print_license()
    print_header(bus_type)
    print_module_header(bus_type, is_dft)
    print_registers_offsets(bus_type)
    print_wires(bus_type, is_dft)
    print_registers(bus_type)
    print_GCLK_register(bus_type)
    if IP.get("flags"):
        print_IRQ_registers(bus_type)
    else:
        print("    assign IRQ = 1'b0;\n")
    print_instance_to_wrap(bus_type)
    if bus_type == "WB":
        print_wb_dat_o(bus_type)
    else:
        print_rdata(bus_type)
    print_fifos(bus_type)
    print("endmodule")

def print_tb_duv(bus_type):
    print(f"\n    {IP['info']['name']}_{bus_type} DUV (")
    print(f"        `TB_{bus_type}_SLAVE_CONN", end="")
    interfaces = IP.get("external_interface", [])
    if interfaces:
        print(",")
        for index, interface in enumerate(interfaces):
            comma = "," if index != len(interfaces) - 1 else ""
            print(f"        .{interface['name']}({interface['name']}){comma}")
    else:
        print()
    print("    );")

def print_tb_reg_offsets(bus_type):
    entries = [(f"{reg['name'].upper()}_REG_OFFSET", reg["offset"]) for reg in IP.get("registers", [])]
    if IP.get("flags"):
        entries.extend((("IM_REG_OFFSET", IM_OFF), ("IC_REG_OFFSET", IC_OFF), ("RIS_REG_OFFSET", RIS_OFF), ("MIS_REG_OFFSET", MIS_OFF)))
    if _clock_gated():
        entries.append(("GCLK_REG_OFFSET", CLK_GATE_OFF))
    if not entries:
        return
    print(f"    localparam [`{bus_type}_AW-1:0]")
    for index, (name, offset) in enumerate(entries):
        comma = "," if index != len(entries) - 1 else ";"
        print(f"        {name} = `{bus_type}_AW'h{offset:04X}{comma}")
    print()

def print_tb(bus_type):
    print_license()
    print(f"/* THIS FILE IS GENERATED, edit it to complete the testbench */\n")
    print(f"`timescale\t\t1ns/1ps\n")
    print(f"`default_nettype\tnone\n")
    print(f"`define\t\t\t{bus_type}_AW\t\t\t{BUS_AW}")
    print("`define\t\t\tMS_TB_SIMTIME\t\t1_000_000\n")
    print(f"`include\t\t\"tb_macros.vh\"\n")


    print(f"module {IP['info']['name']}_{bus_type}_tb;\n")


    print("\t// Change the following parameters as desired")
    print("\tparameter real CLOCK_PERIOD = 100.0;")
    print("\tparameter real RESET_DURATION = 999.0;\n")

    print("\t// DON NOT Change the following parameters")
    print_tb_reg_offsets(bus_type)


    print(f"\t`TB_{bus_type}_SIG\n")


    if IP.get("external_interface", []):
        # Print details of each interface
        for index, ifc in enumerate(IP.get('external_interface', [])):
            if(ifc['direction'] == "input"):
                print("\treg\t", end='')
            else:
                print("\twire\t", end='')
            print(f"[{ifc['width']-1}:0]\t{ifc['name']};")

    if bus_type == "AHBL":
        clk = "HCLK"
        rst = "HRESETn"
        rst_pol = "1'b0"
    elif bus_type == "APB":
        clk = "PCLK"
        rst = "PRESETn"
        rst_pol = "1'b0"
    elif bus_type == "WB":
        clk = "clk_i"
        rst = "rst_i"
        rst_pol = "1'b1"

    print(f"\n\t`TB_CLK({clk}, CLOCK_PERIOD)")
    #print(f"\t`TB_SRSTN({'HRESETn' if bus_type == 'AHBL' else 'PRESETn'}, {'HCLK' if bus_type == 'AHBL' else 'PCLK'}, RESET_DURATION)")
    print(f"\t`TB_ESRST({rst}, {rst_pol}, {clk}, RESET_DURATION)")
    print(f"\t`TB_DUMP(\"{bus_type}_{IP['info']['name']}_tb.vcd\", {IP['info']['name']}_{bus_type}_tb, 0)")
    print(f"\t`TB_FINISH(`MS_TB_SIMTIME)")


    print_tb_duv(bus_type)


    print(f"\n\t`include \"{bus_type.lower()}_tasks.vh\"\n")


    print("\t`TB_TEST_EVENT(test1)\n")
    print("\tinitial begin\n"
            "\t\t#999 -> e_assert_reset;\n"
            "\t\t@(e_reset_done);\n\n"
            "\t\t// Perform Test 1\n"
            "\t\t#1000 -> e_test1_start;\n"
            "\t\t@(e_test1_done);\n\n"
            "\t\t// Perform other tests\n\n"
            "\t\t// Finish the simulation\n"
            "\t\t#1000 $finish();\n"         
            "\tend\n\n")
        
    print("\t// Test 1\n"
            "\t`TB_TEST_BEGIN(test1)"
            "\n\t\t// Test 1 code goes here\n"
            "\n\t`TB_TEST_END(test1)")


    print("endmodule")


def print_reg_def():
    """Generate a C register header with correctly ordered reserved words."""
    ip_name = IP["info"]["name"].upper()
    print_license()
    print(f"#ifndef {ip_name}_REGS_H")
    print(f"#define {ip_name}_REGS_H\n")
    print("#include <stdint.h>\n")
    print("#ifndef IO_TYPES")
    print("#define IO_TYPES")
    print("#define __R  volatile const uint32_t")
    print("#define __W  volatile       uint32_t")
    print("#define __RW volatile       uint32_t")
    print("#endif\n")

    for reg in IP.get("registers", []):
        fields = reg.get("fields") or [{"name": reg["name"], "bit_offset": 0, "bit_width": reg["size"]}]
        for field in fields:
            width = _param_default(field["bit_width"], f"registers.{reg['name']}.fields.{field['name']}.bit_width")
            shift = field["bit_offset"]
            mask = ((1 << width) - 1) << shift
            prefix = f"{ip_name}_{reg['name'].upper()}_REG_{field['name'].upper()}"
            print(f"#define {prefix}_BIT ((uint32_t){shift})")
            print(f"#define {prefix}_MASK ((uint32_t)0x{mask:X})")
        width = _param_default(reg["size"], f"registers.{reg['name']}.size")
        print(f"#define {ip_name}_{reg['name'].upper()}_REG_MAX_VALUE ((uint32_t)0x{((1 << width) - 1):X})\n")

    flag_bit = 0
    for flag in IP.get("flags", []):
        width = _port_width(flag["port"])
        mask = ((1 << width) - 1) << flag_bit
        print(f"#define {ip_name}_{flag['name'].upper()}_FLAG ((uint32_t)0x{mask:X})")
        flag_bit += width
    if IP.get("flags"):
        print()

    # Build a unified memory map, then fill every gap with reserved words.
    memory_map = [(reg["offset"], reg["name"], reg["mode"]) for reg in IP.get("registers", [])]
    if IP.get("flags"):
        memory_map.extend(((IM_OFF, "IM", "rw"), (MIS_OFF, "MIS", "r"), (RIS_OFF, "RIS", "r"), (IC_OFF, "IC", "w")))
    if _clock_gated():
        memory_map.append((CLK_GATE_OFF, "GCLK", "w"))
    memory_map.sort(key=lambda item: item[0])

    print(f"typedef struct _{ip_name}_TYPE_ {{")
    cursor = 0
    reserved_index = 0
    if not memory_map:
        print("    __R reserved_0[1];")
    for offset, name, mode in memory_map:
        gap_words = (offset - cursor) // 4
        if gap_words > 0:
            print(f"    __R reserved_{reserved_index}[{gap_words}];")
            reserved_index += 1
        c_type = {"r": "__R", "w": "__W", "rw": "__RW"}[mode]
        print(f"    {c_type} {name};")
        cursor = offset + 4
    print(f"}} {ip_name}_TYPE;")
    print(f"typedef {ip_name}_TYPE *{ip_name}_TYPE_PTR;\n")
    print(f"#endif /* {ip_name}_REGS_H */")

def print_bf():
   for r in IP["registers"]:
       print(f"\n{r['name']}.json")
       print("<img src=\"https://svg.wavedrom.com/{reg:[", end="")
       if not "fields" in r:
           if isinstance(r["size"], int):
               size = int(r["size"])
           else:
               size = get_param_default(r["size"])
           print(f"{{name:'{r['name']}', bits:{size}}},", end="")
           print(f"{{bits: {32-size}}}" , end="")
       else:
           l = 0
           for f in r["fields"]:
               if f["bit_offset"] > l:
                   print(f"{{bits: {f['bit_offset']-l}}},", end="")
                   l = f["bit_offset"]
               if isinstance(f["bit_width"], int):
                   size = int(f["bit_width"])
               else:
                   size = get_param_default(f["bit_width"])
               l = l + size
               print(f"{{name:'{f['name']}', bits:{size}}},", end="")
           print(f"{{bits: {32-l}}}", end="")
       #print("], config: {hspace: width, lanes: 2, hflip: true}}")
       print("], config: {lanes: 2, hflip: true}} \"/>")


def print_reg_bf(r):
   print("<img src=\"https://svg.wavedrom.com/{reg:[", end="")
   if not "fields" in r:
       if isinstance(r["size"], int):
           size = int(r["size"])
       else:
           size = get_param_default(r["size"])
       print(f"{{name:'{r['name']}', bits:{size}}},", end="")
       print(f"{{bits: {32-size}}}" , end="")
   else:
       l = 0
       for f in r["fields"]:
           if f["bit_offset"] > l:
               print(f"{{bits: {f['bit_offset']-l}}},", end="")
               l = f["bit_offset"]
           if isinstance(f["bit_width"], int):
               size = int(f["bit_width"])
           else:
               size = get_param_default(f["bit_width"])
           l = l + size
           print(f"{{name:'{f['name']}', bits:{size}}},", end="")
       print(f"{{bits: {32-l}}}", end="")
       #print("], config: {hspace: width, lanes: 2, hflip: true}}")
   print("], config: {lanes: 2, hflip: true}} \"/>")


def print_md_tables():
    """Generate concise IP documentation from fields actually present in YAML."""
    info = IP["info"]
    print(f"# {info['name']}\n")
    if info.get("description"):
        print(info["description"] + "\n")
    bus = info.get("bus", [])
    if isinstance(bus, str):
        buses = [bus.upper()]
    else:
        buses = [str(item).upper() for item in bus]
    print("## Interfaces\n")
    print("Supported wrapper bus type(s): " + (", ".join(buses) if buses else "not specified") + ".\n")
    print("## Registers\n")
    if IP.get("registers"):
        print("| Register | Offset | Width | Access | Description |")
        print("|---|---:|---:|---|---|")
        for reg in IP["registers"]:
            width = _param_default(reg["size"], f"registers.{reg['name']}.size")
            description = str(reg.get("description", "")).replace("|", "\\|")
            print(f"| {reg['name']} | 0x{reg['offset']:04X} | {width} | {reg['mode']} | {description} |")
    else:
        print("No memory-mapped registers are defined.\n")
    for reg in IP.get("registers", []):
        if reg.get("fields"):
            print(f"\n### {reg['name']} fields\n")
            print("| Bit offset | Field | Width |")
            print("|---:|---|---:|")
            for field in reg["fields"]:
                width = _param_default(field["bit_width"], f"registers.{reg['name']}.fields.{field['name']}.bit_width")
                print(f"| {field['bit_offset']} | {field['name']} | {width} |")
    if IP.get("flags"):
        print("\n## Interrupt flags\n")
        for flag in IP["flags"]:
            print(f"- **{flag['name']}**: {flag.get('description', '')} (source: `{flag['port']}`)")
    if IP.get("parameters"):
        print("\n## Parameters\n")
        print("| Parameter | Default | Description |")
        print("|---|---|---|")
        for parameter in IP["parameters"]:
            print(f"| {parameter['name']} | {parameter['default']} | {parameter.get('description', '')} |")
    if IP.get("ports"):
        print("\n## Wrapped-IP ports\n")
        print("| Port | Direction | Width | Description |")
        print("|---|---|---:|---|")
        for port in IP["ports"]:
            the_param_default = _param_default(port['width'], f'ports.{port["name"]}.width')
            print(f"| {port['name']}) | {port['direction']} | {the_param_default} | {port.get('description', '')} |")
    if IP.get("external_interface"):
        print("\n## External interfaces\n")
        print("| Name | IP port | Direction | Width | Description |")
        print("|---|---|---|---:|---|")
        for interface in IP["external_interface"]:
            print(f"| {interface['name']} | {interface['port']} | {interface['direction']} | {interface['width']} | {interface.get('description', '')} |")
    if _explicit_power_pins():
        power = _power_pins()
        print(f"\n## Power pins\n\nSupply: `{power['supply']}`  \nGround: `{power['ground']}`\n")
    if _clock_gated():
        print("\n## Clock gating\n\nClock gating is enabled through the `GCLK` register. In DFT mode, `sc_testmode` forces the gated clock on.\n")

def print_help():
    print("Usage: wrapgen.py IP.yml|-json [-wb|-apb|-ahbl] [-tb|-ch|-md] [-dft] [-o OUTPUT] [--check]")
    print("  -wb       Generate a Wishbone wrapper")
    print("  -apb      Generate an APB wrapper")
    print("  -ahbl     Generate an AHB-Lite wrapper")
    print("  -tb       Generate a starter Verilog testbench")
    print("  -ch       Generate a C register header")
    print("  -md       Generate Markdown documentation")
    print("  -dft      Enable DFT wrapper port/clock-gating behavior")
    print("  -o FILE   Write output to FILE instead of stdout")
    print("  --check   Validate the configuration without generating output")

def exit_with_message(msg):
    _error(msg)

def process_fifos():
    """Expand FIFO descriptions into ordinary memory-mapped registers."""
    registers = IP.setdefault("registers", [])
    for index, fifo in enumerate(IP.get("fifos", [])):
        required = ("name", "address_width", "level_port", "threshold_port", "flush_port")
        missing = [key for key in required if key not in fifo]
        if missing:
            _error(f"fifos[{index}] is missing required key(s): {', '.join(missing)}")
        name = str(fifo["name"]).upper()
        width = fifo["address_width"]
        registers.extend([
            {
                "name": f"{name}_LEVEL", "size": width, "mode": "r", "fifo": False,
                "offset": LEVEL_OFF + 0x10 * index, "description": f"{name} Level Register",
                "read_port": fifo["level_port"],
            },
            {
                "name": f"{name}_THRESHOLD", "size": width, "mode": "w", "fifo": False,
                "offset": THRESHOLD_OFF + 0x10 * index, "description": f"{name} Threshold Register",
                "write_port": fifo["threshold_port"],
            },
            {
                "name": f"{name}_FLUSH", "size": 1, "mode": "w", "fifo": False,
                "offset": FLUSH_OFF + 0x10 * index, "description": f"{name} Flush Register",
                "write_port": fifo["flush_port"], "auto_clear": True,
            },
        ])

def validate_ip_config(bus_type=None, is_dft=False):
    """Validate structure and cross-references before emitting any HDL."""
    if not isinstance(IP, dict):
        _error("The configuration root must be a YAML/JSON mapping.")
    for key in ("info", "clock", "reset"):
        if not isinstance(IP.get(key), dict):
            _error(f"Missing required top-level mapping: {key}:")
    info = IP["info"]
    IP["clock"].setdefault("gated", False)
    for key in ("name",):
        if key not in info:
            _error(f"info.{key} is required.")
    _identifier(info["name"], "info.name")
    _identifier(IP["clock"].get("name"), "clock.name")
    _identifier(IP["reset"].get("name"), "reset.name")
    if IP["clock"]["name"] == IP["reset"]["name"]:
        _error("clock.name and reset.name must be different signals.")
    reset_level = IP["reset"].get("level")
    if isinstance(reset_level, bool) or reset_level not in (0, 1):
        _error("reset.level must be integer 0 (active low) or 1 (active high).")

    # Normalize optional collections so the emitters have predictable inputs.
    for key in ("parameters", "ports", "external_interface", "registers", "flags", "fifos"):
        if key not in IP or IP[key] is None:
            IP[key] = []
        if not isinstance(IP[key], list):
            _error(f"{key} must be a list.")

    param_names = set()
    for index, param in enumerate(IP["parameters"]):
        _identifier(param.get("name"), f"parameters[{index}].name")
        if param["name"] in param_names:
            _error(f"Duplicate parameter name: {param['name']}.")
        if "default" not in param:
            _error(f"parameters[{index}] ({param['name']}) is missing default.")
        param_names.add(param["name"])

    port_names = set()
    port_directions = {}
    for index, port in enumerate(IP["ports"]):
        _identifier(port.get("name"), f"ports[{index}].name")
        if port["name"] in port_names:
            _error(f"Duplicate IP port name: {port['name']}.")
        width = _param_default(port.get("width"), f"ports[{index}].width")
        if width < 1:
            _error(f"ports[{index}].width must resolve to a positive integer.")
        if port.get("direction") not in ("input", "output", "inout"):
            _error(f"ports[{index}].direction must be input, output, or inout.")
        port_names.add(port["name"])
        port_directions[port["name"]] = port["direction"]

    external_names = set()
    external_directions = {}
    external_widths = {}
    target_port_names = set()
    for index, interface in enumerate(IP["external_interface"]):
        _identifier(interface.get("name"), f"external_interface[{index}].name")
        _identifier(interface.get("port"), f"external_interface[{index}].port")
        if interface["name"] in external_names:
            _error(f"Duplicate external interface name: {interface['name']}.")
        if interface["port"] in target_port_names:
            _error(f"Duplicate wrapped-IP external port mapping: {interface['port']}.")
        if interface.get("direction") not in ("input", "output", "inout"):
            _error(f"external_interface[{index}].direction must be input, output, or inout.")
        if not isinstance(interface.get("width"), int) or isinstance(interface.get("width"), bool) or interface["width"] < 1:
            _error(f"external_interface[{index}].width must be a positive integer.")
        if "sync" in interface:
            interface["sync"] = _boolean_setting(interface["sync"], f"external_interface[{index}] ({interface['name']}).sync")
        if interface.get("sync", False) and interface["direction"] != "input":
            _error(f"external_interface[{index}] ({interface['name']}): synchronizers are only supported on input interfaces.")
        external_names.add(interface["name"])
        external_directions[interface["name"]] = interface["direction"]
        external_widths[interface["name"]] = interface["width"]
        target_port_names.add(interface["port"])

    if external_names & port_names:
        collision = sorted(external_names & port_names)[0]
        _error(f"Signal {collision!r} is declared in both external_interface and ports.")
    if target_port_names & port_names:
        collision = sorted(target_port_names & port_names)[0]
        _error(f"Wrapped-IP port {collision!r} is mapped by both external_interface and ports.")
    internal_names = {IP["clock"]["name"], IP["reset"]["name"]}
    if internal_names & (port_names | external_names):
        collision = sorted(internal_names & (port_names | external_names))[0]
        _error(f"Signal {collision!r} collides with the configured clock/reset connection.")
    if internal_names & target_port_names:
        collision = sorted(internal_names & target_port_names)[0]
        _error(f"Wrapped-IP port {collision!r} is used as both clock/reset and an external interface.")

    power = _power_pins()
    if power["supply"] == power["ground"]:
        _error("power.supply and power.ground must have different names.")
    if power["supply"] in (IP["clock"]["name"], IP["reset"]["name"]) or power["ground"] in (IP["clock"]["name"], IP["reset"]["name"]):
        _error("Configured power pin names cannot collide with the clock or reset signal names.")
    if power["supply"] in external_names or power["ground"] in external_names or power["supply"] in target_port_names or power["ground"] in target_port_names:
        _error("Power pin names cannot collide with external_interface names or target ports.")
    if power["supply"] in port_names or power["ground"] in port_names:
        _error("Power pin names are wrapper-level ports; do not also list them under ports.")

    # These names are introduced by the bus-wrapper port macros, not by the
    # user YAML. Catch collisions before they become confusing HDL diagnostics.
    bus_port_names = {
        "WB": {"clk_i", "rst_i", "adr_i", "dat_i", "dat_o", "sel_i", "cyc_i", "stb_i", "ack_o", "we_i", "IRQ"},
        "APB": {"PCLK", "PRESETn", "PADDR", "PSEL", "PENABLE", "PWRITE", "PWDATA", "PRDATA", "PREADY", "PSLVERR", "IRQ"},
        "AHBL": {"HCLK", "HRESETn", "HADDR", "HTRANS", "HWRITE", "HSIZE", "HBURST", "HPROT", "HWDATA", "HRDATA", "HREADY", "HREADYOUT", "HRESP", "IRQ"},
    }
    reserved_wrapper_names = set(bus_port_names.get(bus_type, set()))
    if is_dft:
        reserved_wrapper_names.add("sc_testmode")
    for label, names in (("clock.name", {IP["clock"]["name"]}),
                         ("reset.name", {IP["reset"]["name"]}),
                         ("power pins", {power["supply"], power["ground"]}),
                         ("external_interface", external_names),
                         ("ports", port_names)):
        collision = sorted(names & reserved_wrapper_names)
        if collision:
            _error(f"{label} name {collision[0]!r} collides with a {bus_type} wrapper port.")

    for index, fifo in enumerate(IP["fifos"]):
        for key in ("name", "register", "type", "data_port", "control_port", "address_width", "level_port", "threshold_port", "flush_port"):
            if key not in fifo:
                _error(f"fifos[{index}] is missing required key {key!r}.")
        _identifier(fifo["name"], f"fifos[{index}].name")
        _identifier(fifo["register"], f"fifos[{index}].register")
        if fifo["type"] not in ("read", "write"):
            _error(f"fifos[{index}].type must be 'read' or 'write'.")
        for key in ("data_port", "control_port", "level_port", "threshold_port", "flush_port"):
            if fifo.get(key) not in port_names:
                _error(f"fifos[{index}].{key} references undeclared IP port {fifo.get(key)!r}.")
        expected_fifo_directions = {
            "data_port": "input" if fifo["type"] == "write" else "output",
            "control_port": "input",
            "level_port": "output",
            "threshold_port": "input",
            "flush_port": "input",
        }
        for key, expected in expected_fifo_directions.items():
            actual = port_directions[fifo[key]]
            if actual != expected:
                _error(f"fifos[{index}].{key} ({fifo[key]!r}) must be an IP {expected} port, but is declared {actual}.")
        address_width = _param_default(fifo.get("address_width"), f"fifos[{index}].address_width")
        if _port_width(fifo["level_port"]) != address_width or _port_width(fifo["threshold_port"]) != address_width:
            _error(f"fifos[{index}]: level_port and threshold_port widths must match address_width ({address_width}).")
        if _port_width(fifo["flush_port"]) != 1 or _port_width(fifo["control_port"]) != 1:
            _error(f"fifos[{index}]: flush_port and control_port must be one bit wide.")

    # Expand FIFO-generated registers only after the source collections are checked.
    process_fifos()
    seen_reg_names = set()
    seen_offsets = {}
    addr_limit = 1 << BUS_AW
    for index, reg in enumerate(IP["registers"]):
        where = f"registers[{index}]"
        _identifier(reg.get("name"), f"{where}.name")
        name = reg["name"]
        if name in seen_reg_names:
            _error(f"Duplicate register name: {name}.")
        seen_reg_names.add(name)
        reserved_reg_names = set()
        if IP["flags"]:
            reserved_reg_names.update(("IM", "MIS", "RIS", "IC"))
        if _clock_gated():
            reserved_reg_names.add("GCLK")
        if name in reserved_reg_names:
            _error(f"Register name {name!r} is reserved for an automatically generated register.")
        if reg.get("mode") not in ("r", "w", "rw"):
            _error(f"{where} ({name}).mode must be 'r', 'w', or 'rw'.")
        if not isinstance(reg.get("offset"), int) or isinstance(reg.get("offset"), bool) or reg["offset"] < 0:
            _error(f"{where} ({name}).offset must be a non-negative integer.")
        if reg["offset"] % 4:
            _error(f"{where} ({name}).offset 0x{reg['offset']:X} is not 32-bit aligned.")
        if reg["offset"] + 4 > addr_limit:
            _error(f"{where} ({name}).offset exceeds the {BUS_AW}-bit bus address range.")
        if reg["offset"] in seen_offsets:
            _error(f"Register offset collision at 0x{reg['offset']:X}: {seen_offsets[reg['offset']]} and {name}.")
        seen_offsets[reg["offset"]] = name
        size = _param_default(reg.get("size"), f"{where} ({name}).size")
        if not 1 <= size <= 32:
            _error(f"{where} ({name}).size must resolve to a value from 1 through 32.")
        mode = reg["mode"]
        for option in ("auto_clear", "byte_access"):
            if option in reg:
                reg[option] = _boolean_setting(reg[option], f"{where} ({name}).{option}")
        fields = reg.get("fields", [])
        if not isinstance(fields, list):
            _error(f"{where} ({name}).fields must be a list when provided.")
        if _is_fifo_register(reg):
            if fields:
                _error(f"{where} ({name}): fifo: true registers use the fifos: mapping and must not define fields.")
            continue
        coverage = [False] * size
        field_names = set()
        for field_index, field in enumerate(fields):
            if not isinstance(field, dict):
                _error(f"{where} ({name}).fields[{field_index}] must be a mapping.")
            fwhere = f"{where} ({name}).fields[{field_index}]"
            _identifier(field.get("name"), f"{fwhere}.name")
            if field["name"] in field_names:
                _error(f"{fwhere}: duplicate field name {field['name']!r}.")
            field_names.add(field["name"])
            offset = field.get("bit_offset")
            if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
                _error(f"{fwhere}.bit_offset must be a non-negative integer.")
            width = _param_default(field.get("bit_width"), f"{fwhere}.bit_width")
            if width < 1 or offset + width > size:
                _error(f"{fwhere} spans bits {offset} through {offset + width - 1}, outside {name}[{size-1}:0].")
            for bit in range(offset, offset + width):
                if coverage[bit]:
                    _error(f"{fwhere} overlaps another field at bit {bit}.")
                coverage[bit] = True
            if "auto_clear" in field:
                field["auto_clear"] = _boolean_setting(field["auto_clear"], f"{fwhere}.auto_clear")
            if mode in ("r", "rw") and not isinstance(field.get("read_port"), str):
                _error(f"{fwhere}.read_port is required for mode {mode}.")
            if mode in ("w", "rw") and not isinstance(field.get("write_port"), str):
                _error(f"{fwhere}.write_port is required for mode {mode}.")
        fields.sort(key=lambda field: field["bit_offset"])
        if mode == "r" and not fields and not isinstance(reg.get("read_port"), str):
            _error(f"{where} ({name}) needs read_port or fields with read_port entries.")
        if mode == "w" and not fields and not isinstance(reg.get("write_port"), str):
            _error(f"{where} ({name}) needs write_port or fields with write_port entries.")
        if mode == "rw":
            if fields:
                if not all(coverage):
                    _error(f"{where} ({name}): rw fields must cover the full register without gaps.")
            elif not (isinstance(reg.get("read_port"), str) and isinstance(reg.get("write_port"), str)):
                _error(f"{where} ({name}) in rw mode needs both read_port and write_port, or complete fields.")
        if reg.get("auto_clear", False) and mode != "w":
            _error(f"{where} ({name}): auto_clear is only valid for write-only registers.")
        if any(field.get("auto_clear", False) for field in fields) and mode != "w":
            _error(f"{where} ({name}): field auto_clear is only valid for write-only registers.")
        if reg.get("auto_clear", False) and fields:
            _error(f"{where} ({name}): do not combine register-level auto_clear with field-level definitions.")
        if reg.get("byte_access", False) and (size != 32 or bus_type not in (None, "APB")):
            _error(f"{where} ({name}): byte_access requires a 32-bit APB register.")

    for index, fifo in enumerate(IP["fifos"]):
        if fifo["register"] not in seen_reg_names:
            _error(f"fifos[{index}].register {fifo['register']!r} does not name a declared register.")
        matching = next(reg for reg in IP["registers"] if reg["name"] == fifo["register"])
        if not _is_fifo_register(matching):
            _error(f"fifos[{index}].register {fifo['register']!r} must refer to a register with fifo: true.")
        expected_mode = "w" if fifo["type"] == "write" else "r"
        if matching["mode"] != expected_mode:
            _error(f"fifos[{index}].register {fifo['register']!r} must use mode {expected_mode!r} for FIFO type {fifo['type']!r}.")
        if _param_default(matching["size"], f"registers.{matching['name']}.size") != _port_width(fifo["data_port"]):
            _error(f"fifos[{index}]: data_port width must match register {matching['name']!r} width.")

    # Reserved windows owned by interrupt and clock-gating registers.
    reserved = []
    if IP["flags"]:
        reserved.append((INT_REG_OFF, INT_REG_OFF + 0x10, "interrupt registers"))
    if _clock_gated():
        reserved.append((CLK_GATE_OFF, CLK_GATE_OFF + 4, "GCLK register"))
    for offset, name in seen_offsets.items():
        for start, end, owner in reserved:
            if start <= offset < end:
                _error(f"Register {name} at 0x{offset:X} overlaps the reserved {owner} window 0x{start:X}-0x{end-1:X}.")

    total_flag_width = sum(_port_width(flag.get("port")) for flag in IP["flags"])
    if total_flag_width > 32:
        _error(f"Interrupt flags occupy {total_flag_width} bits; the generated IRQ registers support at most 32 bits.")
    flag_names = set()
    for index, flag in enumerate(IP["flags"]):
        _identifier(flag.get("name"), f"flags[{index}].name")
        if flag["name"] in flag_names:
            _error(f"Duplicate interrupt flag name: {flag['name']}.")
        if flag["name"] in port_names:
            _error(f"Interrupt flag name {flag['name']!r} collides with an IP port.")
        flag_names.add(flag["name"])
        if flag.get("port") not in port_names:
            _error(f"flags[{index}] ({flag.get('name')}): port {flag.get('port')!r} is not declared under ports.")
        if port_directions[flag["port"]] != "output":
            _error(f"flags[{index}] ({flag['name']}): source port {flag['port']!r} must be declared as an IP output.")

    # Register signal references may be slices (e.g. bus[7:0]). Validate both
    # the base port name and its direction from the wrapped IP's perspective.
    def check_register_signal(reg_name, reference, expected_direction, context, expected_width=None):
        if not isinstance(reference, str) or not reference.strip():
            _error(f"register {reg_name}: {context} must be a non-empty signal expression.")
        base = re.match(r"^([A-Za-z_][A-Za-z0-9_$]*)", reference.strip())
        if not base:
            _error(f"register {reg_name}: cannot parse signal expression {reference!r} in {context}.")
        signal = base.group(1)
        if signal not in port_names and signal not in external_names:
            _error(f"register {reg_name}: signal {reference!r} references undeclared IP or external port {signal!r}.")
        actual_direction = port_directions.get(signal, external_directions.get(signal))
        if actual_direction != expected_direction:
            _error(f"register {reg_name}: {context} {reference!r} must connect to an IP {expected_direction} port, but {signal!r} is declared {actual_direction}.")

        # Check directly-sized identifiers and constant part-selects. Leave
        # more complex legal expressions to the HDL compiler.
        match = re.fullmatch(r"\s*[A-Za-z_][A-Za-z0-9_$]*\s*(?:\[\s*(\d+)\s*(?::\s*(\d+)\s*)?\])?\s*", reference)
        if match and expected_width is not None:
            declared_width = _port_width(signal) if signal in port_names else external_widths[signal]
            if match.group(1) is None:
                connected_width = declared_width
            else:
                msb = int(match.group(1))
                lsb = int(match.group(2)) if match.group(2) is not None else msb
                connected_width = abs(msb - lsb) + 1
                if max(msb, lsb) >= declared_width:
                    _error(f"register {reg_name}: signal slice {reference!r} exceeds declared width {declared_width}.")
            if connected_width != expected_width:
                _error(f"register {reg_name}: {context} {reference!r} is {connected_width} bits wide; expected {expected_width}.")

    for reg in IP["registers"]:
        if _is_fifo_register(reg):
            continue
        reg_width = _param_default(reg["size"], f"registers.{reg['name']}.size")
        for key, expected in (("read_port", "output"), ("write_port", "input")):
            if key in reg:
                check_register_signal(reg["name"], reg[key], expected, key, reg_width)
        for field in reg.get("fields", []):
            field_width = _param_default(field["bit_width"], f"registers.{reg['name']}.fields.{field['name']}.bit_width")
            for key, expected in (("read_port", "output"), ("write_port", "input")):
                if key in field:
                    check_register_signal(reg["name"], field[key], expected, f"field {field['name']}.{key}", field_width)


def _load_config(filename):
    path = Path(filename)
    if not path.is_file():
        _error(f"Input file does not exist or is not a file: {path}")
    try:
        if path.suffix.lower() == ".json":
            with path.open("r", encoding="utf-8") as stream:
                data = json.load(stream)
        elif path.suffix.lower() in (".yaml", ".yml"):
            with path.open("r", encoding="utf-8") as stream:
                data = yaml.safe_load(stream)
        else:
            _error(f"Unsupported input extension {path.suffix!r}; expected .yaml, .yml, or .json.")
    except json.JSONDecodeError as exc:
        _error(f"JSON parse error in {path}:{exc.lineno}:{exc.colno}: {exc.msg}")
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = f"{path}:{mark.line + 1}:{mark.column + 1}" if mark else str(path)
        _error(f"YAML parse error at {location}: {exc}")
    except OSError as exc:
        _error(f"Could not read {path}: {exc}")
    if not isinstance(data, dict):
        _error("The configuration file must contain a top-level mapping.")
    return data


def main(argv=None):
    global IP, BUS_AW, INT_REG_OFF, FIFO_REG_OFF, CLK_GATE_OFF
    global IC_OFF, RIS_OFF, IM_OFF, MIS_OFF, FLUSH_OFF, THRESHOLD_OFF, LEVEL_OFF

    parser = argparse.ArgumentParser(add_help=True, description="Generate APB, AHB-Lite, or Wishbone IP wrappers.")
    parser.add_argument("config", help="IP description in YAML or JSON format")
    bus_group = parser.add_mutually_exclusive_group()
    bus_group.add_argument("-apb", action="store_true", help="generate APB wrapper")
    bus_group.add_argument("-ahbl", action="store_true", help="generate AHB-Lite wrapper")
    bus_group.add_argument("-wb", action="store_true", help="generate Wishbone wrapper")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("-tb", action="store_true", help="generate testbench")
    mode_group.add_argument("-ch", action="store_true", help="generate C register header")
    mode_group.add_argument("-md", action="store_true", help="generate Markdown documentation")
    parser.add_argument("-dft", action="store_true", help="enable DFT wrapper behavior")
    parser.add_argument("-o", "--output", help="write generated output to this file")
    parser.add_argument("--check", action="store_true", help="validate configuration only")
    parser.add_argument("--debug", action="store_true", help="show traceback for unexpected errors")
    args = parser.parse_args(argv)

    bus_type = "APB" if args.apb else "AHBL" if args.ahbl else "WB" if args.wb else None
    if not (args.md or args.ch or args.check) and bus_type is None:
        parser.error("select one bus type: -wb, -apb, or -ahbl")
    if args.dft and (args.md or args.ch or args.tb):
        parser.error("-dft is applicable only when generating an RTL wrapper")

    try:
        IP = _load_config(args.config)
        info = IP.get("info", {}) if isinstance(IP.get("info", {}), dict) else {}
        BUS_AW = info.get("bus_aw", 16)
        if not isinstance(BUS_AW, int) or isinstance(BUS_AW, bool) or not 1 <= BUS_AW <= 32:
            _error("info.bus_aw must be an integer from 1 through 32.")
        INT_REG_OFF = info.get("irq_reg_offset", 0xFF00)
        FIFO_REG_OFF = info.get("fifo_reg_offset", 0xFE00)
        for key, value in (("irq_reg_offset", INT_REG_OFF), ("fifo_reg_offset", FIFO_REG_OFF)):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0 or value % 4:
                _error(f"info.{key} must be a non-negative, 32-bit-aligned integer.")
        CLK_GATE_OFF = INT_REG_OFF + 0x10
        IC_OFF, RIS_OFF, IM_OFF, MIS_OFF = (0x0C + INT_REG_OFF, 0x08 + INT_REG_OFF, INT_REG_OFF, 0x04 + INT_REG_OFF)
        FLUSH_OFF, THRESHOLD_OFF, LEVEL_OFF = (0x8 + FIFO_REG_OFF, 0x4 + FIFO_REG_OFF, FIFO_REG_OFF)

        validate_ip_config(bus_type, is_dft=args.dft)
        address_limit = 1 << BUS_AW
        if IP["flags"] and INT_REG_OFF + 0x10 > address_limit:
            _error(f"The configured IRQ register window at 0x{INT_REG_OFF:X} does not fit in the {BUS_AW}-bit bus address space.")
        if IP["fifos"]:
            last_fifo_flush_end = FLUSH_OFF + 0x10 * (len(IP["fifos"]) - 1) + 4
            if last_fifo_flush_end > address_limit:
                _error(f"The configured FIFO register window at 0x{FIFO_REG_OFF:X} does not fit in the {BUS_AW}-bit bus address space.")
        if _clock_gated() and CLK_GATE_OFF + 4 > address_limit:
            _error(f"The configured GCLK register at 0x{CLK_GATE_OFF:X} does not fit in the {BUS_AW}-bit bus address space.")
        IP["registers"].sort(key=lambda reg: reg["offset"])
        if args.check:
            print(f"Configuration OK: {args.config}")
            return 0

        if args.md:
            generator = print_md_tables
        elif args.ch:
            generator = print_reg_def
        elif args.tb:
            generator = lambda: print_tb(bus_type)
        else:
            generator = lambda: print_bus_wrapper(bus_type, is_dft=args.dft)

        if args.output:
            output_path = Path(args.output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with output_path.open("w", encoding="utf-8", newline="\n") as output_stream:
                with redirect_stdout(output_stream):
                    generator()
        else:
            generator()
        return 0
    except ConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        if args.debug:
            raise
        print(f"ERROR: unexpected {type(exc).__name__}: {exc}", file=sys.stderr)
        print("Re-run with --debug to see the traceback.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

