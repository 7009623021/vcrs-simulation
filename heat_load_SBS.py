"""
Heat Load Model — Side by Side Concealed Condenser Refrigerator
================================================================
Freezer = LEFT compartment   Fresh food = RIGHT compartment

Condensers present on: back wall, left side wall, right side wall.
  → Heat leak through condenser walls = Q_int from condenser_side_by_side.py
  → Heat leak through bare walls (top, bottom, doors, partition) = here

Can be used standalone OR imported by VCRS_Coupling_SBS.py.
The inp dict accepts keys from EITHER this file OR the coupling file.

REQUIRES: No external dependencies
"""

import math

# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 1 — USER INPUTS
# ═══════════════════════════════════════════════════════════════════════════════

def get_input(prompt, default):
    val = input(f"  {prompt} [default: {default}]: ").strip()
    if not val:
        return default
    try:
        return type(default)(val)
    except ValueError:
        return default


def collect_inputs():
    print("\n" + "=" * 70)
    print("  SIDE BY SIDE — HEAT LOAD CALCULATOR")
    print("  Freezer = LEFT   |   Fresh food = RIGHT")
    print("=" * 70)

    print("\n### Operating Conditions ###")
    T_amb = get_input("Ambient temperature T_amb [°C]",             43.0)

    print("\n### Freezer Compartment (LEFT) ###")
    T_fz        = get_input("Freezer target temperature [°C]",      -21.0)
    h_fz        = get_input("Freezer internal HTC [W/m²K]",          26.0)
    H_fz_o      = get_input("Freezer outer height [mm]",            1720.0) * 1e-3
    W_fz_o      = get_input("Freezer outer width  [mm]",             394.0) * 1e-3
    D_fz_o      = get_input("Freezer outer depth  [mm]",             610.0) * 1e-3
    H_fz_i      = get_input("Freezer inner height [mm]",            1585.0) * 1e-3
    W_fz_i      = get_input("Freezer inner width  [mm]",             310.0) * 1e-3
    D_fz_i      = get_input("Freezer inner depth  [mm]",             450.0) * 1e-3
    ins_fz_top  = get_input("Freezer top insulation [mm]",            60.0) * 1e-3
    ins_fz_bot  = get_input("Freezer bottom insulation [mm]",         73.3) * 1e-3
    ins_fz_door = get_input("Freezer door insulation [mm]",           60.0) * 1e-3
    t_lin_fz    = get_input("Freezer liner thickness [mm]",            1.5) * 1e-3

    print("\n### Fresh Food Compartment (RIGHT) ###")
    T_ff        = get_input("Fresh food target temperature [°C]",     3.0)
    h_ff        = get_input("Fresh food internal HTC [W/m²K]",        12.0)
    H_ff_o      = get_input("Fresh food outer height [mm]",          1720.0) * 1e-3
    W_ff_o      = get_input("Fresh food outer width  [mm]",           511.0) * 1e-3
    D_ff_o      = get_input("Fresh food outer depth  [mm]",           610.0) * 1e-3
    H_ff_i      = get_input("Fresh food inner height [mm]",          1610.0) * 1e-3
    W_ff_i      = get_input("Fresh food inner width  [mm]",           442.0) * 1e-3
    D_ff_i      = get_input("Fresh food inner depth  [mm]",           570.0) * 1e-3
    ins_ff_top  = get_input("Fresh food top insulation [mm]",          40.0) * 1e-3
    ins_ff_bot  = get_input("Fresh food bottom insulation [mm]",       70.0) * 1e-3
    ins_ff_door = get_input("Fresh food door insulation [mm]",         42.0) * 1e-3
    t_lin_ff    = get_input("Fresh food liner thickness [mm]",          1.5) * 1e-3

    print("\n### Partition Wall ###")
    t_part = get_input("Partition single foam thickness [mm]",        96.0) * 1e-3

    print("\n### Thermal Properties ###")
    k_foam   = get_input("Foam conductivity k_foam [W/mK]",          0.019)
    k_liner  = get_input("Liner conductivity k_liner [W/mK]",        0.21)
    k_os     = get_input("Outer sheet conductivity k_os [W/mK]",     45.0)
    t_os     = get_input("Outer sheet thickness t_os [mm]",           0.3) * 1e-3
    h_out    = get_input("External HTC h_outside [W/m²K]",            8.0)
    k_gasket = get_input("Gasket conductivity k_gasket [W/mK]",       0.1)

    print("\n### Gasket Geometry ###")
    t_gask_fz = get_input("Freezer gasket contact depth [mm]",       16.2) * 1e-3
    w_gask_fz = get_input("Freezer gasket profile width [mm]",       20.5) * 1e-3
    t_gask_ff = get_input("Fresh food gasket contact depth [mm]",    16.2) * 1e-3
    w_gask_ff = get_input("Fresh food gasket profile width [mm]",    20.5) * 1e-3

    print("\n### Condenser Q_int Inputs ###")
    Q_int_fz = get_input("Q_int_fz from condenser model [W]",         0.0)
    Q_int_ff = get_input("Q_int_ff from condenser model [W]",         0.0)

    return dict(
        T_amb=T_amb, T_fz=T_fz, T_ff=T_ff,
        # HTC keys — both naming conventions supported
        h_fz=h_fz,   h_fz_inside=h_fz,
        h_ff=h_ff,   h_ff_inside=h_ff,
        h_out=h_out, h_outside=h_out,
        # Freezer dimensions
        H_fz_o=H_fz_o, W_fz_o=W_fz_o, D_fz_o=D_fz_o,
        H_fz_i=H_fz_i, W_fz_i=W_fz_i, D_fz_i=D_fz_i,
        ins_fz_top=ins_fz_top, ins_fz_bot=ins_fz_bot, ins_fz_door=ins_fz_door,
        t_lin_fz=t_lin_fz,
        # Fresh food dimensions
        H_ff_o=H_ff_o, W_ff_o=W_ff_o, D_ff_o=D_ff_o,
        H_ff_i=H_ff_i, W_ff_i=W_ff_i, D_ff_i=D_ff_i,
        ins_ff_top=ins_ff_top, ins_ff_bot=ins_ff_bot, ins_ff_door=ins_ff_door,
        t_lin_ff=t_lin_ff,
        # Partition
        t_part=t_part,
        # Thermal properties — both naming conventions supported
        k_foam=k_foam, k_liner=k_liner,
        k_os=k_os, t_os=t_os,
        k_gasket=k_gasket,
        # Gasket
        t_gask_fz=t_gask_fz, w_gask_fz=w_gask_fz,
        t_gask_ff=t_gask_ff, w_gask_ff=w_gask_ff,
        # Q_int
        Q_int_fz=Q_int_fz, Q_int_ff=Q_int_ff,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 2 — AREA AND RESISTANCE HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def log_mean_area(A_outer, A_inner):
    if abs(A_outer - A_inner) < 1e-10:
        return A_outer
    return (A_outer - A_inner) / math.log(A_outer / A_inner)

def R_conv(h, A):
    return 1.0 / (h * A)

def R_cond(t, k, A):
    return t / (k * A)

def R_total_wall(t_ins, t_liner, k_foam, k_liner,
                 t_os, k_os, h_inside, h_outside,
                 A_outer, A_inner):
    A_lm = log_mean_area(A_outer, A_inner)
    return (R_conv(h_outside, A_outer) +
            R_cond(t_os,    k_os,    A_outer) +
            R_cond(t_ins,   k_foam,  A_lm) +
            R_cond(t_liner, k_liner, A_lm) +
            R_conv(h_inside, A_inner))

def R_total_partition(t_foam, t_liner, k_foam, k_liner,
                      h_fz, h_ff, A_fz, A_ff):
    A_lm = log_mean_area(A_fz, A_ff)
    return (R_conv(h_fz,    A_fz) +
            R_cond(t_liner, k_liner, A_lm) +
            R_cond(t_foam,  k_foam,  A_lm) +
            R_cond(t_liner, k_liner, A_lm) +
            R_conv(h_ff,    A_ff))

def R_gasket(k_gasket, perimeter, thickness, width):
    return thickness / (k_gasket * perimeter * width)


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 3 — HEAT LOAD CALCULATOR
# ═══════════════════════════════════════════════════════════════════════════════

def compute_heat_load_sbs(inp, verbose=True):
    """
    Side by Side heat load calculator.
    Freezer = LEFT,  Fresh food = RIGHT.

    Accepts inp dict from either:
      - collect_inputs() in this file (standalone use)
      - VCRS_Coupling_SBS.py collect_inputs() (coupled use)

    Both naming conventions supported via .get() with fallbacks.
    verbose=False suppresses console output during coupling iteration.
    """
    T_amb = inp['T_amb']
    T_fz  = inp['T_fz']
    T_ff  = inp['T_ff']

    # HTC — accept both naming conventions
    h_fz = inp.get('h_fz',      inp.get('h_fz_inside', 26.0))
    h_ff = inp.get('h_ff',      inp.get('h_ff_inside', 12.0))
    h_o  = inp.get('h_out',     inp.get('h_outside',    8.0))

    # Thermal properties
    k_f  = inp.get('k_foam',    0.019)
    k_l  = inp.get('k_liner',   0.21)
    k_os = inp.get('k_os',      45.0)
    t_os = inp.get('t_os',      0.3e-3)
    k_g  = inp.get('k_gasket',  0.1)

    # Liner thicknesses
    t_lin_fz = inp.get('t_lin_fz', 1.5e-3)
    t_lin_ff = inp.get('t_lin_ff', 1.5e-3)

    # Partition foam
    t_part = inp.get('t_part', 96e-3)

    # Gasket geometry
    t_gask_fz = inp.get('t_gask_fz', 16.2e-3)
    w_gask_fz = inp.get('w_gask_fz', 20.5e-3)
    t_gask_ff = inp.get('t_gask_ff', 16.2e-3)
    w_gask_ff = inp.get('w_gask_ff', 20.5e-3)

    # Q_int from condenser model
    Q_int_fz = inp.get('Q_int_fz', 0.0)
    Q_int_ff = inp.get('Q_int_ff', 0.0)

    # Cabinet dimensions — freezer
    H_fz_o = inp.get('H_fz_o', 1720e-3); W_fz_o = inp.get('W_fz_o', 394e-3)
    D_fz_o = inp.get('D_fz_o',  610e-3)
    H_fz_i = inp.get('H_fz_i', 1585e-3); W_fz_i = inp.get('W_fz_i', 310e-3)
    D_fz_i = inp.get('D_fz_i',  450e-3)
    ins_fz_top  = inp.get('ins_fz_top',  60e-3)
    ins_fz_bot  = inp.get('ins_fz_bot',  73.3e-3)
    ins_fz_door = inp.get('ins_fz_door', 60e-3)

    # Cabinet dimensions — fresh food
    H_ff_o = inp.get('H_ff_o', 1720e-3); W_ff_o = inp.get('W_ff_o', 511e-3)
    D_ff_o = inp.get('D_ff_o',  610e-3)
    H_ff_i = inp.get('H_ff_i', 1610e-3); W_ff_i = inp.get('W_ff_i', 442e-3)
    D_ff_i = inp.get('D_ff_i',  570e-3)
    ins_ff_top  = inp.get('ins_ff_top',  40e-3)
    ins_ff_bot  = inp.get('ins_ff_bot',  70e-3)
    ins_ff_door = inp.get('ins_ff_door', 42e-3)

    # ── Areas ─────────────────────────────────────────────────────────────────
    A_fz = {
        'top_outer':    W_fz_o*D_fz_o, 'top_inner':    W_fz_i*D_fz_i,
        'bottom_outer': W_fz_o*D_fz_o, 'bottom_inner': W_fz_i*D_fz_i,
        'door_outer':   H_fz_o*W_fz_o, 'door_inner':   H_fz_i*W_fz_i,
        'right_inner':  H_fz_i*D_fz_i,
    }
    A_ff = {
        'top_outer':    W_ff_o*D_ff_o, 'top_inner':    W_ff_i*D_ff_i,
        'bottom_outer': W_ff_o*D_ff_o, 'bottom_inner': W_ff_i*D_ff_i,
        'door_outer':   H_ff_o*W_ff_o, 'door_inner':   H_ff_i*W_ff_i,
        'left_inner':   H_ff_i*D_ff_i,
    }

    # ── Freezer bare walls ────────────────────────────────────────────────────
    R = R_total_wall(ins_fz_top, t_lin_fz, k_f, k_l, t_os, k_os,
                     h_fz, h_o, A_fz['top_outer'], A_fz['top_inner'])
    Q_fz_top = (T_amb - T_fz) / R

    R = R_total_wall(ins_fz_bot, t_lin_fz, k_f, k_l, t_os, k_os,
                     h_fz, h_o, A_fz['bottom_outer'], A_fz['bottom_inner'])
    Q_fz_bottom = (T_amb - T_fz) / R

    R = R_total_wall(ins_fz_door, t_lin_fz, k_f, k_l, t_os, k_os,
                     h_fz, h_o, A_fz['door_outer'], A_fz['door_inner'])
    Q_fz_door = (T_amb - T_fz) / R

    perim_fz = 2*(H_fz_o + W_fz_o)
    Q_fz_gasket = (T_amb - T_fz) / R_gasket(k_g, perim_fz, t_gask_fz, w_gask_fz)

    # Partition: freezer right ↔ fresh food left
    R_part = R_total_partition(t_part, t_lin_fz, k_f, k_l,
                               h_fz, h_ff,
                               A_fz['right_inner'], A_ff['left_inner'])
    Q_partition = (T_ff - T_fz) / R_part

    # ── Fresh food bare walls ─────────────────────────────────────────────────
    R = R_total_wall(ins_ff_top, t_lin_ff, k_f, k_l, t_os, k_os,
                     h_ff, h_o, A_ff['top_outer'], A_ff['top_inner'])
    Q_ff_top = (T_amb - T_ff) / R

    R = R_total_wall(ins_ff_bot, t_lin_ff, k_f, k_l, t_os, k_os,
                     h_ff, h_o, A_ff['bottom_outer'], A_ff['bottom_inner'])
    Q_ff_bottom = (T_amb - T_ff) / R

    R = R_total_wall(ins_ff_door, t_lin_ff, k_f, k_l, t_os, k_os,
                     h_ff, h_o, A_ff['door_outer'], A_ff['door_inner'])
    Q_ff_door = (T_amb - T_ff) / R

    perim_ff = 2*(H_ff_o + W_ff_o)
    Q_ff_gasket = (T_amb - T_ff) / R_gasket(k_g, perim_ff, t_gask_ff, w_gask_ff)

    # ── Totals ────────────────────────────────────────────────────────────────
    Q_fz_bare  = Q_fz_top + Q_fz_bottom + Q_fz_door + Q_fz_gasket + Q_partition
    Q_ff_bare  = Q_ff_top + Q_ff_bottom + Q_ff_door + Q_ff_gasket
    Q_fz_total = Q_int_fz + Q_fz_bare
    Q_ff_total = Q_int_ff + Q_ff_bare
    Q_total    = Q_fz_total + Q_ff_total

    if verbose:
        D = "=" * 70;  S = "─" * 70
        print(f"\n{D}")
        print("  SIDE BY SIDE — HEAT LOAD CALCULATION")
        print("  Freezer = LEFT  |  Fresh food = RIGHT")
        print(D)
        print(f"  T_amb={T_amb}°C  |  T_fz={T_fz}°C  |  T_ff={T_ff}°C")
        print(f"\n{S}\n  FREEZER COMPARTMENT (LEFT)\n{S}")
        print(f"  Q_int  (condenser walls)           = {Q_int_fz:8.2f} W")
        print(f"  Q_top  (bare top wall)             = {Q_fz_top:8.2f} W")
        print(f"  Q_bot  (bare bottom wall)          = {Q_fz_bottom:8.2f} W")
        print(f"  Q_door (bare door)                 = {Q_fz_door:8.2f} W")
        print(f"  Q_part (partition, FF→FZ)          = {Q_partition:8.2f} W")
        print(f"  Q_gask (door gasket)               = {Q_fz_gasket:8.2f} W")
        print(f"  {'─'*42}")
        print(f"  FREEZER TOTAL HEAT LOAD            = {Q_fz_total:8.2f} W")
        print(f"\n{S}\n  FRESH FOOD COMPARTMENT (RIGHT)\n{S}")
        print(f"  Q_int  (condenser walls)           = {Q_int_ff:8.2f} W")
        print(f"  Q_top  (bare top wall)             = {Q_ff_top:8.2f} W")
        print(f"  Q_bot  (bare bottom wall)          = {Q_ff_bottom:8.2f} W")
        print(f"  Q_door (bare door)                 = {Q_ff_door:8.2f} W")
        print(f"  Q_part (partition loss to freezer) = {Q_partition:8.2f} W")
        print(f"  Q_gask (door gasket)               = {Q_ff_gasket:8.2f} W")
        print(f"  {'─'*42}")
        print(f"  FRESH FOOD TOTAL HEAT LOAD         = {Q_ff_total:8.2f} W")
        print(f"\n{D}")
        print(f"  TOTAL CABINET HEAT LOAD            = {Q_total:8.2f} W")
        print(D)

    return {
        'Q_fz_int': Q_int_fz,       'Q_fz_top': Q_fz_top,
        'Q_fz_bottom': Q_fz_bottom, 'Q_fz_door': Q_fz_door,
        'Q_fz_partition': Q_partition, 'Q_fz_gasket': Q_fz_gasket,
        'Q_fz_bare': Q_fz_bare,     'Q_fz_total': Q_fz_total,
        'Q_ff_int': Q_int_ff,       'Q_ff_top': Q_ff_top,
        'Q_ff_bottom': Q_ff_bottom, 'Q_ff_door': Q_ff_door,
        'Q_ff_partition': Q_partition, 'Q_ff_gasket': Q_ff_gasket,
        'Q_ff_bare': Q_ff_bare,     'Q_ff_total': Q_ff_total,
        'Q_total': Q_total,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 4 — ENTRY POINT
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    inp = collect_inputs()
    results = compute_heat_load_sbs(inp, verbose=True)
