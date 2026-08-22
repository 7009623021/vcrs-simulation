"""
Full VCRS Coupling — Side by Side Concealed Condenser
======================================================
Couples three models into one automated steady-state solution:
  1. Hot-wall condenser model  (condenser_side_by_side.py)
  2. Cabinet heat load model   (heat_load_concealed_condenser.py)
  3. Refrigeration cycle model (this file)

Refrigeration cycle: R600a, Variable speed compressor,
                     Capillary tube + SLHX (counter-flow arrangement)

SLHX energy balance (Effectiveness-NTU, Option B):
  C_hot  = cp_liq  (liquid line — per unit mass flow)
  C_cold = cp_vap  (suction line — per unit mass flow)
  C_min  = min(C_hot, C_cold)  [per unit mass flow, m_dot cancels]
  q_slhx = eps_slhx * C_min * (T_dryer_inlet - T_evap_out)  [J/kg]
  T_suction      = T_evap_out    + q_slhx / cp_vap
  T_dryer_outlet = T_dryer_inlet - q_slhx / cp_liq

Condenser balance (CORRECT):
  Q_cond_cycle = Q_amb + Q_int_fz + Q_int_ff
  (condenser rejects heat to BOTH ambient AND interior)

Capillary tube mass flow: Sarker-Jeong (2012) pi-type correlation
Compressor model: simple volumetric (m_dot = rho_suc*V_disp*freq*eta_v)

Iteration structure:
  Outer loop → converge P_cond  (condenser heat balance)
  Inner loop → converge freq    (cabinet heat balance)

Outputs:
  P_cond, T_dis, m_dot, freq
  Q_amb, Q_int_fz, Q_int_ff, Qt
  Ref_cap, W_comp, COP, RTR, EC [kWh/month]
  Full P-h diagram with all state points

Author : Based on Espíndola et al. (2020) framework
REQUIRES: CoolProp, numpy, matplotlib
All three files must be in the same folder:
  VCRS_Coupling_SBS.py
  condenser_side_by_side.py
  heat_load_concealed_condenser.py
"""


import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import LogLocator, FuncFormatter
import sys
import os

# ── CoolProp ─────────────────────────────────────────────────────────────────
try:
    from CoolProp.CoolProp import PropsSI
    print("✔  CoolProp loaded.")
except ImportError:
    print("✘  CoolProp not found. Install with: pip install CoolProp")
    sys.exit(1)

REF = 'IsoButane'   # R600a

# ── Import condenser model (Espíndola Part 1) ─────────────────────────────────
try:
    from condenser_side_by_side import run_condenser, WALLS
    _condenser_imported = True
    print("✔  condenser_side_by_side.py loaded.")
except ImportError:
    _condenser_imported = False
    print("⚠  condenser_side_by_side.py not found — using fallback placeholder.")

# ── Import heat load model ────────────────────────────────────────────────────
from heat_load_SBS import compute_heat_load_sbs


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 1 — USER INPUTS  (taken from user with defaults from your file)
# ═══════════════════════════════════════════════════════════════════════════════

def get_input(prompt, default):
    """Ask user for input, return default if blank."""
    val = input(f"{prompt} [default: {default}]: ").strip()
    return type(default)(val) if val else default


def collect_inputs():
    """Collect all user inputs with defaults matching your working file."""
    print("\n" + "=" * 70)
    print("  SBS CONCEALED CONDENSER — INPUT PARAMETERS")
    print("=" * 70)

    print("\n### Cabinet Operating Conditions ###")
    T_amb = get_input("Ambient temperature T_amb [°C]",         43.0)
    T_fz  = get_input("Freezer target temperature T_fz [°C]",   -21.0)
    T_ff  = get_input("Fresh food target temperature T_ff [°C]",  3.0)

    print("\n### Evaporator ###")
    dT_evap = get_input("Evaporator subcooling below T_fz [K] (T_evap = T_fz - this)", 1.0)
    T_evap_in  = T_fz - dT_evap
    superheat  = get_input("Evaporator superheat [K]",           2.0)
    T_evap_out = T_evap_in + superheat
    Qfan       = get_input("Fan motor heat dissipation Qfan [W]", 0.0)

    print("\n### SLHX ###")
    eps_slhx = get_input("SLHX effectiveness eps_slhx [-]",      0.95)

    print("\n### Compressor ###")
    V_disp   = get_input("Swept volume V_disp [cm³]",            13.0) * 1e-6
    eta_v    = get_input("Volumetric efficiency eta_v [-]",       0.70)
    eta_is   = get_input("Isentropic efficiency eta_is [-]",      0.75)
    freq_min = get_input("Minimum compressor frequency [Hz]",     20.0)
    freq_max = get_input("Maximum compressor frequency [Hz]",     65.0)

    print("\n### Capillary Tube ###")
    D_cap = get_input("Capillary inner diameter D_cap [mm]",      0.8) * 1e-3
    L_cap = get_input("Capillary length L_cap [m]",               2.8)

    print("\n### Cabinet Thermal Properties ###")
    k_foam    = get_input("Foam conductivity k_foam [W/mK]",      0.019)
    k_liner   = get_input("Liner conductivity k_liner [W/mK]",    0.21)
    t_lin     = get_input("Liner thickness t_lin [mm]",           1.5) * 1e-3
    h_fz_ins  = get_input("Freezer internal HTC h_fz_inside [W/m²K]", 26.0)
    h_ff_ins  = get_input("Fresh food internal HTC h_ff_inside [W/m²K]", 12.0)
    h_out     = get_input("External HTC h_outside [W/m²K]",       8.0)
    k_gasket  = get_input("Gasket conductivity k_gasket [W/mK]",  0.1)
    t_gasket  = get_input("Gasket contact depth t_gasket [mm]",   16.2) * 1e-3
    h_gasket  = get_input("Gasket profile height h_gasket [mm]",  20.5) * 1e-3
    t_part    = get_input("Partition foam thickness t_part [mm]",  50.0) * 1e-3

    print("\n### Iteration Settings ###")
    w_outer   = get_input("Outer loop relaxation factor w_outer [-]", 0.15)
    w_inner   = get_input("Inner loop relaxation factor w_inner [-]", 0.25)
    P_cond_0  = get_input("Initial P_cond guess [bar]",            6.0)
    freq_0    = get_input("Initial frequency guess [Hz]",          35.0)

    inp = dict(
        T_amb=T_amb, T_fz=T_fz, T_ff=T_ff,
        T_evap_in=T_evap_in, T_evap_out=T_evap_out, Qfan=Qfan,
        eps_slhx=eps_slhx,
        V_disp=V_disp, eta_v=eta_v, eta_is=eta_is,
        freq_min=freq_min, freq_max=freq_max,
        D_cap=D_cap, L_cap=L_cap,
        k_foam=k_foam, k_liner=k_liner, t_lin=t_lin,
        h_fz_inside=h_fz_ins, h_ff_inside=h_ff_ins, h_outside=h_out,
        k_gasket=k_gasket, t_gasket=t_gasket, h_gasket=h_gasket,
        t_part=t_part,
        w_outer=w_outer, w_inner=w_inner,
        P_cond_0=P_cond_0, freq_0=freq_0,
    )

    # Cabinet dimensions for heat load model
    inp.update({
        'h_fz': inp['h_fz_inside'], 'h_ff': inp['h_ff_inside'],
        'h_out': inp['h_outside'],
        'k_os': 45.0,
        't_os': 0.3e-3,
        'H_fz_o': 1720e-3, 'W_fz_o': 394e-3, 'D_fz_o': 610e-3,
        'H_fz_i': 1585e-3, 'W_fz_i': 310e-3, 'D_fz_i': 450e-3,
        'H_ff_o': 1720e-3, 'W_ff_o': 511e-3, 'D_ff_o': 610e-3,
        'H_ff_i': 1610e-3, 'W_ff_i': 442e-3, 'D_ff_i': 570e-3,
        'ins_fz_top': 60e-3, 'ins_fz_bot': 73.3e-3, 'ins_fz_door': 60e-3,
        'ins_ff_top': 40e-3, 'ins_ff_bot': 70e-3, 'ins_ff_door': 42e-3,
        't_lin_fz': 1.5e-3, 't_lin_ff': 1.5e-3,
        't_part': 96e-3, 'k_gasket': 0.1,
        't_gask_fz': 16.2e-3, 'w_gask_fz': 20.5e-3,
        't_gask_ff': 16.2e-3, 'w_gask_ff': 20.5e-3,
        'Q_int_fz': 0.0, 'Q_int_ff': 0.0,
        # Auto-calculated line pressure drops (typical values)
        'dP_evap_line':    0.05,   # bar — evaporator pressure drop
        'dP_suction_line': 0.03,   # bar — suction line pressure drop
    })

    return inp


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 2 — REFRIGERANT PROPERTY HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def T_sat(P_bar):
    """Saturation temperature [°C] at pressure P [bar]."""
    return PropsSI('T', 'P', P_bar*1e5, 'Q', 0.5, REF) - 273.15

def P_sat(T_C):
    """Saturation pressure [bar] at temperature T [°C]."""
    return PropsSI('P', 'T', T_C+273.15, 'Q', 0.5, REF) / 1e5


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 3 — SARKER-JEONG CAPILLARY TUBE CORRELATION (2012)
# ═══════════════════════════════════════════════════════════════════════════════

def m_dot_cap_sarker(P_cond_bar, P_evap_bar, T_dryer_outlet_C,
                     D_cap_m, L_cap_m):
    """
    Mass flow rate through capillary tube [kg/s]
    using Sarker-Jeong (2012) pi-type correlation for R600a.
    Reference: Sarker D., Jeong J.H. (2012), Int. J. Refrigeration 35, 974-983
    """
    # Push slightly into subcooled liquid to avoid saturation boundary issues
    P_in = P_cond_bar * 1e5 * 1.005

    rho_in = PropsSI('D', 'T', T_dryer_outlet_C+273.15, 'P', P_in, REF)
    mu_in  = PropsSI('V', 'T', T_dryer_outlet_C+273.15, 'P', P_in, REF)
    cp_in  = PropsSI('C', 'T', T_dryer_outlet_C+273.15, 'P', P_in, REF)

    T_evap_sat = T_sat(P_evap_bar)
    rho_evap_l = PropsSI('D', 'T', T_evap_sat+273.15, 'Q', 0, REF)
    rho_evap_v = PropsSI('D', 'T', T_evap_sat+273.15, 'Q', 1, REF)
    h_fg = (PropsSI('H', 'T', T_evap_sat+273.15, 'Q', 1, REF) -
            PropsSI('H', 'T', T_evap_sat+273.15, 'Q', 0, REF))

    T_sat_cond = T_sat(P_cond_bar)
    dT_sub = max(T_sat_cond - T_dryer_outlet_C, 0.0)
    dP     = (P_cond_bar - P_evap_bar) * 1e5

    pi1 = dP * D_cap_m**2 / (mu_in * L_cap_m * (dP/rho_in)**0.5)
    pi2 = rho_in / rho_evap_l
    pi3 = rho_evap_v / rho_evap_l
    pi4 = cp_in * dT_sub / h_fg
    pi5 = D_cap_m * (dP * rho_in)**0.5 / mu_in

    C  = 0.0414;  a1 = 0.4990;  a2 = -0.1640
    a3 = 0.0530;  a4 = 0.0580;  a5 =  0.5010

    pi_product = (max(pi1,1e-10)**a1 * max(pi2,1e-10)**a2 *
                  max(pi3,1e-10)**a3 * max(pi4+1,1e-10)**a4 *
                  max(pi5,1e-10)**a5)

    return max(C * pi_product * rho_in * D_cap_m**2, 1e-6)


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 4 — CONDENSER MODEL INTERFACE
# ═══════════════════════════════════════════════════════════════════════════════

def _compute_lc_zones():
    """
    Compute total condenser tube length in freezer zone (lc_fz)
    and fresh food zone (lc_ff) from WALLS geometry in condenser_side_by_side.py.
    Used in Espíndola Part II Eq. 2 and 3.
    """
    lc_fz = 0.0;  lc_ff = 0.0
    for wall in WALLS:
        for pas in wall['passes']:
            if wall['name'] == 'left':
                lc_fz += pas['L']
            elif wall['name'] == 'right':
                lc_ff += pas['L']
            elif wall['name'] == 'back':
                if pas['side'] == 'freezer':
                    lc_fz += pas['L']
                else:
                    lc_ff += pas['L']
    return lc_fz, lc_ff


def run_condenser_model(T_amb, P_cond, T_in, m_dot_kgh):
    """
    Interface to Espíndola Part 1 hot-wall condenser model.
    Calls run_condenser() from condenser_side_by_side.py.

    Returns: Q_amb, Q_int_fz, Q_int_ff, lc_fz, lc_ff, dP_total_bar
    """
    if _condenser_imported:
        r = run_condenser(
            T_amb=T_amb, P_cond=P_cond,
            T_in=T_in, m_dot_kgh=m_dot_kgh,
            N_cells_per_pass=100,   # 100 for speed during iteration
                                    # increase to 200 for final run
        )
        lc_fz, lc_ff = _compute_lc_zones()
        return (r['Q_amb'], r['Q_int_fz'], r['Q_int_ff'],
                lc_fz, lc_ff, r['dP_total_bar'])
    else:
        # Fallback — fixed ratio from validated 32.551m SBS results
        h_in  = PropsSI('H', 'T', T_in+273.15, 'P', P_cond*1e5, REF)
        h_out = PropsSI('H', 'P', P_cond*1e5,  'Q', 0,           REF)
        Q_tot = (m_dot_kgh/3600.0) * (h_in - h_out)
        Q_amb    = Q_tot * 0.679
        Q_int    = Q_tot * 0.321
        Q_int_fz = Q_int * (35.95/76.30)
        Q_int_ff = Q_int * (40.34/76.30)
        lc_fz = 8.188*(9.94/23.09) + 11.955
        lc_ff = 8.188*(13.15/23.09) + 12.417
        return Q_amb, Q_int_fz, Q_int_ff, lc_fz, lc_ff, 0.4   # default dP


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 5 — CYCLE STATE POINTS
# ═══════════════════════════════════════════════════════════════════════════════

def compute_cycle(P_cond_bar, P_evap_bar, freq_hz,
                  T_evap_out_C, T_dryer_inlet_C, inp):
    """
    Compute all VCRS cycle state points.

    State points:
      1e : evaporator inlet  (after isenthalpic expansion)
      1o : evaporator outlet (superheated vapour)
      1s : compressor inlet  (after SLHX suction side)
      2  : compressor outlet (discharge)
      3  : condenser outlet  (saturated liquid)
      3s : expansion device inlet (after SLHX liquid side)

    SLHX — Effectiveness-NTU, m_dot cancels:
      q_slhx [J/kg] = eps * C_min_per_mdot * (T_dryer_inlet - T_evap_out)
      C_min_per_mdot = min(cp_liq, cp_vap)
      T_suction      = T_evap_out    + q_slhx / cp_vap
      T_dryer_outlet = T_dryer_inlet - q_slhx / cp_liq
    """
    eps   = inp['eps_slhx']
    V_d   = inp['V_disp']
    eta_v = inp['eta_v']
    eta_i = inp['eta_is']

    # ── Auto-calculated line pressure drops (no user input needed) ────────
    # Heuristic: discharge and liquid line drops are fractions of condenser dP
    # Evap and suction line drops are typical fixed values for household refrig
    dP_cond_bar     = inp.get('dP_cond_bar', 0.0)            # from condenser model
    dP_discharge_ln = 0.5 * dP_cond_bar      # bar — comp outlet → cond inlet
    dP_liquid_ln    = 0.3 * dP_cond_bar      # bar — cond outlet → exp device
    dP_evap_ln      = inp.get('dP_evap_line',    0.05)       # bar — evaporator
    dP_suction_ln   = inp.get('dP_suction_line', 0.03)       # bar — suction line

    # Pressure circuit (CORRECT physics):
    #   P_discharge (comp out)  = P_cond + dP_discharge_ln
    #   P_cond_outlet           = P_cond - dP_cond  (already accounted)
    #   P_exp_inlet             = P_cond_outlet - dP_liquid_ln
    #   P_evap_outlet           = P_evap - dP_evap_ln
    #   P_suction (comp inlet)  = P_evap_outlet - dP_suction_ln
    P_discharge   = P_cond_bar + dP_discharge_ln
    P_cond_outlet = P_cond_bar - dP_cond_bar
    P_exp_inlet   = max(P_cond_outlet - dP_liquid_ln, P_evap_bar + 0.1)
    P_evap_out    = max(P_evap_bar - dP_evap_ln, 0.1)
    P_suction     = max(P_evap_out  - dP_suction_ln, 0.1)

    # ── State 1o — evaporator outlet ─────────────────────────────────────
    h_1o = PropsSI('H', 'T', T_evap_out_C+273.15,
                   'P', P_evap_out*1e5, REF)

    # ── SLHX — Effectiveness-NTU, m_dot cancels ──────────────────────────
    cp_v = PropsSI('C', 'T', T_evap_out_C+273.15,
                   'P', P_evap_out*1e5*0.995, REF)
    cp_l = PropsSI('C', 'T', T_dryer_inlet_C+273.15,
                   'P', P_cond_bar*1e5*1.005, REF)

    C_min_per_mdot = min(cp_v, cp_l)

    q_slhx = eps * C_min_per_mdot * (T_dryer_inlet_C - T_evap_out_C)

    T_suction_C    = T_evap_out_C    + q_slhx / cp_v
    T_dryer_outlet = T_dryer_inlet_C - q_slhx / cp_l

    # ── State 1s — compressor inlet (at P_suction, after suction line dP) ──
    h_1s = PropsSI('H', 'T', T_suction_C+273.15, 'P', P_suction*1e5, REF)
    s_1s = PropsSI('S', 'T', T_suction_C+273.15, 'P', P_suction*1e5, REF)

    # ── Compressor — mass flow rate ───────────────────────────────────────
    rho_suc = PropsSI('D', 'T', T_suction_C+273.15, 'P', P_suction*1e5, REF)
    m_dot   = rho_suc * V_d * freq_hz * eta_v   # [kg/s]

    # ── State 2 — compressor outlet (at P_discharge) ──────────────────────
    h_2s  = PropsSI('H', 'P', P_discharge*1e5, 'S', s_1s, REF)
    h_2   = h_1s + (h_2s - h_1s) / eta_i
    T_dis = PropsSI('T', 'H', h_2, 'P', P_discharge*1e5, REF) - 273.15

    # ── State 3 — condenser outlet (saturated liquid at P_cond_outlet) ────
    h_3 = PropsSI('H', 'P', P_cond_outlet*1e5, 'Q', 0, REF)
    T_3 = T_sat(P_cond_outlet)

    # ── State 3s — expansion device inlet (after SLHX liquid side + dP) ───
    h_3s = PropsSI('H', 'T', T_dryer_outlet+273.15,
                   'P', P_exp_inlet*1e5, REF)

    # ── State 1e — evaporator inlet (isenthalpic expansion) ───────────────
    h_1e = h_3s
    h_f_e = PropsSI('H', 'P', P_evap_bar*1e5, 'Q', 0, REF)
    h_g_e = PropsSI('H', 'P', P_evap_bar*1e5, 'Q', 1, REF)
    x_1e  = max(0.0, min(1.0, (h_1e-h_f_e)/max(h_g_e-h_f_e, 1.0)))

    # ── Performance ───────────────────────────────────────────────────────
    Q_cond_cycle = m_dot * (h_2 - h_3s)
    Ref_cap      = m_dot * (h_1o - h_1e)
    W_comp       = m_dot * (h_2  - h_1s)
    COP          = Ref_cap / max(W_comp, 1.0)

    return {
        'h_1e': h_1e/1000, 'h_1o': h_1o/1000,
        'h_1s': h_1s/1000, 'h_2':  h_2/1000,
        'h_3':  h_3/1000,  'h_3s': h_3s/1000,
        'T_suction':      T_suction_C,
        'T_dis':          T_dis,
        'T_dryer_outlet': T_dryer_outlet,
        'T_dryer_inlet':  T_3,
        'm_dot_kgs':      m_dot,
        'm_dot_kgh':      m_dot * 3600.0,
        'Q_cond_cycle':   Q_cond_cycle,
        'Ref_cap':        Ref_cap,
        'W_comp':         W_comp,
        'COP':            COP,
        'x_1e':           x_1e,
        'rho_suc':        rho_suc,
        # New pressure circuit values
        'P_discharge':    P_discharge,
        'P_cond_outlet':  P_cond_outlet,
        'P_exp_inlet':    P_exp_inlet,
        'P_evap_out':     P_evap_out,
        'P_suction':      P_suction,
        'dP_discharge_ln': dP_discharge_ln,
        'dP_liquid_ln':    dP_liquid_ln,
        'dP_evap_ln':      dP_evap_ln,
        'dP_suction_ln':   dP_suction_ln,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 6 — MAIN COUPLING ITERATION
# ═══════════════════════════════════════════════════════════════════════════════

def run_full_system(inp, verbose=True):
    """
    Steady-state VCRS solution for SBS concealed condenser.

    Outer loop : converge P_cond  (Q_amb + Q_int = Q_cond_cycle)
    Inner loop : converge freq    (Ref_cap = Qt)
    """
    DIV = "=" * 70

    T_amb = inp['T_amb'];  T_fz = inp['T_fz'];  T_ff = inp['T_ff']
    T_evap_in  = inp['T_evap_in']
    T_evap_out = inp['T_evap_out']

    print(f"\n{DIV}")
    print("  SBS CONCEALED CONDENSER — FULL VCRS STEADY STATE SOLUTION")
    print(f"  T_amb={T_amb}°C | T_fz={T_fz}°C | T_ff={T_ff}°C")
    print(DIV)

    # Initial guesses
    P_cond_bar = inp['P_cond_0']
    freq_hz    = inp['freq_0']
    P_evap_bar = P_sat(T_evap_in)
    w_outer    = inp['w_outer']
    w_inner    = inp['w_inner']

    converged = False
    Q_amb = 0.0;  Q_int_fz = 0.0;  Q_int_ff = 0.0
    lc_fz = 0.0;  lc_ff = 0.0

    # ── Outer loop: P_cond ────────────────────────────────────────────────
    for outer in range(100):

        # ── Inner loop: freq ──────────────────────────────────────────────
        for inner in range(100):

            T_cond_sat    = T_sat(P_cond_bar)
            T_dryer_inlet = T_cond_sat   # saturated liquid leaving condenser

            cycle = compute_cycle(P_cond_bar, P_evap_bar,
                                  freq_hz, T_evap_out,
                                  T_dryer_inlet, inp)

            m_dot_kgh      = cycle['m_dot_kgh']
            T_in           = cycle['T_dis']
            T_dryer_outlet = cycle['T_dryer_outlet']

            # Capillary tube mass flow (for reporting only — not driving iteration)
            m_dot_cap = m_dot_cap_sarker(P_cond_bar, P_evap_bar,
                                         T_dryer_outlet,
                                         inp['D_cap'], inp['L_cap'])

            # Condenser model — Espíndola Part 1
            (Q_amb, Q_int_fz, Q_int_ff,
             lc_fz, lc_ff, dP_cond_bar) = run_condenser_model(
                T_amb, P_cond_bar, T_in, m_dot_kgh)

            # Pass dP from condenser back into inp so next compute_cycle uses it
            inp['dP_cond_bar'] = dP_cond_bar

            hl_inp = dict(inp)
            hl_inp['Q_int_fz'] = Q_int_fz
            hl_inp['Q_int_ff'] = Q_int_ff
            Qt = compute_heat_load_sbs(hl_inp, verbose=False)['Q_total']

            # Inner convergence: Ref_cap = Qt
            Ref_cap  = cycle['Ref_cap']
            err_inner = (Ref_cap - Qt) / max(Qt, 1.0)

            freq_new = freq_hz * (Qt / max(Ref_cap, 1.0))
            freq_hz  = np.clip((1-w_inner)*freq_hz + w_inner*freq_new,
                               inp['freq_min'], inp['freq_max'])

            if verbose and inner % 10 == 0:
                print(f"  [outer {outer+1:2d}, inner {inner+1:2d}] "
                      f"freq={freq_hz:.2f}Hz  "
                      f"Ref_cap={Ref_cap:.2f}W  Qt={Qt:.2f}W  "
                      f"m_dot={m_dot_kgh:.3f}kg/h  "
                      f"err={err_inner*100:.2f}%")

            if abs(err_inner) < 0.1:
                break

        # Outer convergence: Q_amb + Q_int = Q_cond_cycle
        Q_cond_cycle = cycle['Q_cond_cycle']
        Q_cond_model = Q_amb + Q_int_fz + Q_int_ff   # total from condenser
        err_outer    = (Q_cond_model - Q_cond_cycle) / max(Q_cond_cycle, 1.0)

        # Capillary balance (reporting only)
        m_dot_comp = cycle['m_dot_kgs']
        err_cap    = (m_dot_comp - m_dot_cap) / max(m_dot_cap, 1e-6)

        # Adjust P_cond
        P_cond_new = P_cond_bar * (Q_cond_cycle / max(Q_cond_model, 1.0))**0.25
        P_cond_new = np.clip(P_cond_new, 4.0, 14.0)
        P_cond_bar = (1-w_outer)*P_cond_bar + w_outer*P_cond_new

        if verbose:
            print(f"\n  [outer {outer+1:2d}] "
                  f"P_cond={P_cond_bar:.4f}bar  "
                  f"Q_cond_model={Q_cond_model:.2f}W  "
                  f"Q_cond_cycle={Q_cond_cycle:.2f}W  "
                  f"err_P={err_outer*100:.2f}%  "
                  f"err_cap={err_cap*100:.1f}%\n")

        if abs(err_outer) < 0.1 and abs(err_inner) < 0.1:
            converged = True
            break

    # ── Final results at converged conditions ─────────────────────────────
    if not converged:
        print("\n  ⚠  Warning: did not fully converge — results are approximate")
    else:
        print(f"\n  ✔  Converged after {outer+1} outer iterations")

    # Final run at full resolution
    T_cond_sat    = T_sat(P_cond_bar)
    T_dryer_inlet = T_cond_sat

    # First call condenser to get final dP, then update inp, then cycle
    (Q_amb, Q_int_fz, Q_int_ff,
     lc_fz, lc_ff, dP_cond_bar) = run_condenser_model(
        T_amb, P_cond_bar, cycle['T_dis'], cycle['m_dot_kgh'])
    inp['dP_cond_bar'] = dP_cond_bar

    cycle = compute_cycle(P_cond_bar, P_evap_bar,
                          freq_hz, T_evap_out, T_dryer_inlet, inp)
    m_dot_kgh = cycle['m_dot_kgh']
    T_in      = cycle['T_dis']

    # Recompute condenser at final cycle state
    (Q_amb, Q_int_fz, Q_int_ff,
     lc_fz, lc_ff, dP_cond_bar) = run_condenser_model(
        T_amb, P_cond_bar, T_in, m_dot_kgh)

    hl_inp = dict(inp)
    hl_inp['Q_int_fz'] = Q_int_fz
    hl_inp['Q_int_ff'] = Q_int_ff
    Qt = compute_heat_load_sbs(hl_inp, verbose=False)['Q_total']

    W_comp  = cycle['W_comp']
    Ref_cap = cycle['Ref_cap']
    COP     = Ref_cap / max(W_comp, 1.0)
    RTR     = Qt / max(Ref_cap, 1.0)
    EC      = 0.72 * RTR * W_comp   # kWh/month

    # ── Print final results ───────────────────────────────────────────────
    print(f"\n{DIV}")
    print("  FINAL STEADY STATE RESULTS")
    print(DIV)

    print(f"\n  ── Cycle ─────────────────────────────────────────")
    print(f"  P_cond        = {P_cond_bar:.4f} bar  (mean condenser pressure)")
    print(f"  T_cond_sat    = {T_cond_sat:.2f} °C")
    print(f"  P_evap        = {P_evap_bar:.4f} bar  (mean evaporator pressure)")
    print(f"  T_evap        = {T_evap_in:.2f} °C")
    print(f"  T_dis         = {cycle['T_dis']:.2f} °C")
    print(f"  T_suction     = {cycle['T_suction']:.2f} °C")
    print(f"  T_dryer_in    = {cycle['T_dryer_inlet']:.2f} °C")
    print(f"  T_dryer_out   = {cycle['T_dryer_outlet']:.2f} °C")
    print(f"  m_dot         = {m_dot_kgh:.4f} kg/h  "
          f"({m_dot_kgh/3.6:.4f} g/s)")
    print(f"  freq          = {freq_hz:.2f} Hz  "
          f"({freq_hz*60:.0f} rpm)")
    print(f"  rho_suc       = {cycle['rho_suc']:.4f} kg/m³")

    print(f"\n  ── Pressure circuit ──────────────────────────────")
    print(f"  P_discharge   = {cycle['P_discharge']:.4f} bar  (compressor outlet)")
    print(f"  P_cond_inlet  = {P_cond_bar:.4f} bar")
    print(f"  P_cond_outlet = {cycle['P_cond_outlet']:.4f} bar  (after cond dP)")
    print(f"  P_exp_inlet   = {cycle['P_exp_inlet']:.4f} bar  (after liquid line)")
    print(f"  P_evap        = {P_evap_bar:.4f} bar")
    print(f"  P_evap_outlet = {cycle['P_evap_out']:.4f} bar  (after evap dP)")
    print(f"  P_suction     = {cycle['P_suction']:.4f} bar  (compressor inlet)")
    print(f"  ── Pressure drops ────────────────────────────────")
    print(f"  dP_discharge_line = {cycle['dP_discharge_ln']:.4f} bar")
    print(f"  dP_condenser      = {dP_cond_bar:.4f} bar  (from condenser model)")
    print(f"  dP_liquid_line    = {cycle['dP_liquid_ln']:.4f} bar")
    print(f"  dP_evap_line      = {cycle['dP_evap_ln']:.4f} bar")
    print(f"  dP_suction_line   = {cycle['dP_suction_ln']:.4f} bar")

    print(f"\n  ── Condenser heat transfer ────────────────────────")
    print(f"  Q_amb         = {Q_amb:.2f} W  (heat to ambient)")
    print(f"  Q_int_fz      = {Q_int_fz:.2f} W  (leak into freezer)")
    print(f"  Q_int_ff      = {Q_int_ff:.2f} W  (leak into fresh food)")
    print(f"  Q_int_total   = {Q_int_fz+Q_int_ff:.2f} W")
    print(f"  Q_cond_model  = {Q_amb+Q_int_fz+Q_int_ff:.2f} W  (Q_amb + Q_int)")
    print(f"  Q_cond_cycle  = {cycle['Q_cond_cycle']:.2f} W  (from enthalpy drop)")

    print(f"\n  ── Cabinet heat load ──────────────────────────────")
    print(f"  Qt_total      = {Qt:.2f} W")
    print(f"  Ref_cap       = {Ref_cap:.2f} W")
    print(f"  Balance error = {abs(Ref_cap-Qt)/max(Qt,1)*100:.2f}%")

    print(f"\n  ── Performance ────────────────────────────────────")
    print(f"  W_comp        = {W_comp:.2f} W")
    print(f"  COP           = {COP:.3f}")
    print(f"  RTR           = {RTR*100:.1f} %")
    print(f"  EC            = {EC:.2f} kWh/month")
    print(DIV)

    return {
        'P_cond': P_cond_bar, 'P_evap': P_evap_bar,
        'T_cond_sat': T_cond_sat,
        'T_dis':  cycle['T_dis'], 'T_suction': cycle['T_suction'],
        'T_dryer_inlet':  cycle['T_dryer_inlet'],
        'T_dryer_outlet': cycle['T_dryer_outlet'],
        'm_dot_kgh': m_dot_kgh, 'freq_hz': freq_hz,
        'Q_amb': Q_amb, 'Q_int_fz': Q_int_fz, 'Q_int_ff': Q_int_ff,
        'Q_int_total': Q_int_fz + Q_int_ff,
        'Q_cond_model': Q_amb + Q_int_fz + Q_int_ff,
        'Q_cond_cycle': cycle['Q_cond_cycle'],
        'Qt': Qt, 'Ref_cap': Ref_cap, 'W_comp': W_comp,
        'COP': COP, 'RTR': RTR, 'EC': EC, 'cycle': cycle,
        'dP_cond':           dP_cond_bar,
        'dP_discharge_line': cycle['dP_discharge_ln'],
        'dP_liquid_line':    cycle['dP_liquid_ln'],
        'dP_evap_line':      cycle['dP_evap_ln'],
        'dP_suction_line':   cycle['dP_suction_ln'],
    }


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 7 — P-h DIAGRAM
# ═══════════════════════════════════════════════════════════════════════════════

def plot_ph_diagram(results, inp, savedir='.'):
    """Full P-h diagram with saturation dome and all VCRS state points."""
    cycle  = results['cycle']
    P_cond = results['P_cond']
    P_evap = results['P_evap']
    T_amb  = inp['T_amb']

    fig, ax = plt.subplots(figsize=(10, 7))

    # Saturation dome
    T_range = np.linspace(-40, 133, 400) + 273.15
    h_f=[]; h_g=[]; P_s=[]
    for T in T_range:
        try:
            P  = PropsSI('P','T',T,'Q',0.5,REF)
            hf = PropsSI('H','T',T,'Q',0,  REF)
            hg = PropsSI('H','T',T,'Q',1,  REF)
            h_f.append(hf/1000); h_g.append(hg/1000); P_s.append(P/1e5)
        except: pass
    ax.plot(h_f, P_s, 'k-', lw=1.5)
    ax.plot(h_g, P_s, 'k-', lw=1.5, label='Saturation dome')

    # State point data
    h = {'1e':cycle['h_1e'],'1o':cycle['h_1o'],'1s':cycle['h_1s'],
         '2': cycle['h_2'], '3': cycle['h_3'], '3s':cycle['h_3s']}
    P = {'1e':P_evap,'1o':P_evap,'1s':P_evap,
         '2': P_cond,'3': P_cond,'3s':P_cond}

    # Process lines
    ax.plot([h['1e'],h['1o']], [P['1e'],P['1o']], 'b-',  lw=2, label='Evaporation (1e→1o)')
    ax.plot([h['1o'],h['1s']], [P['1o'],P['1s']], 'c--', lw=2, label='SLHX suction (1o→1s)')
    ax.plot([h['1s'],h['2']],  [P['1s'],P['2']],  'r-',  lw=2, label='Compression (1s→2)')
    ax.plot([h['2'], h['3']],  [P['2'], P['3']],  'r--', lw=2, label='Condensation (2→3)')
    ax.plot([h['3'], h['3s']], [P['3'], P['3s']], 'm--', lw=2, label='SLHX liquid (3→3s)')
    ax.plot([h['3s'],h['1e']], [P['3s'],P['1e']], 'g-',  lw=2, label='Expansion (3s→1e)')

    # State point markers and labels
    labels = {'1e':'1e\n(Evap.in)','1o':'1o\n(Evap.out)',
              '1s':'1s\n(Comp.in)','2':'2\n(Discharge)',
              '3':'3\n(Cond.out)', '3s':'3s\n(Exp.in)'}
    for pt in ['1e','1o','1s','2','3','3s']:
        ax.plot(h[pt], P[pt], 'ko', ms=8, zorder=5)
        ax.annotate(labels[pt], xy=(h[pt],P[pt]),
                    xytext=(h[pt]*1.005, P[pt]*1.03), fontsize=8)

    # Pressure reference lines
    ax.axhline(P_cond, color='red',  ls=':', lw=0.8, alpha=0.5)
    ax.axhline(P_evap, color='blue', ls=':', lw=0.8, alpha=0.5)
    ax.text(min(h.values())*1.01, P_cond*1.05,
            f'P_cond={P_cond:.2f}bar', color='red', fontsize=8)
    ax.text(min(h.values())*1.01, P_evap*1.15,
            f'P_evap={P_evap:.2f}bar', color='blue', fontsize=8)

    ax.set_yscale('log')
    ax.set_xlabel('Specific Enthalpy [kJ/kg]', fontsize=12)
    ax.set_ylabel('Pressure [bar]', fontsize=12)
    ax.set_title(
        f'P-h Diagram — SBS Concealed Condenser | R600a\n'
        f'T_amb={T_amb}°C  COP={results["COP"]:.2f}  '
        f'EC={results["EC"]:.1f} kWh/month',
        fontsize=11, fontweight='bold')
    ax.yaxis.set_major_locator(LogLocator(base=10.0, subs=[1.0,2.0,5.0]))
    ax.yaxis.set_minor_locator(LogLocator(base=10.0, subs=range(1,10)))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda y,_: f'{y:.1f}'))
    ax.tick_params(axis='y', which='both', labelsize=9)
    ax.legend(fontsize=8, loc='upper left')
    ax.grid(True, which='both', alpha=0.3)
    plt.tight_layout()

    fp = os.path.join(savedir, 'ph_diagram_SBS_VCRS.png')
    plt.savefig(fp, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"\n  ✔  P-h diagram saved: {fp}")


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 9 — ENTRY POINT
# ═══════════════════════════════════════════════════════════════════════════════

def save_results_csv(results, inp, savedir='.'):
    """Save all key results to a CSV file for PPT / reporting."""
    import csv
    fp = os.path.join(savedir, 'SBS_results_summary.csv')
    rows = [
        ('Parameter', 'Value', 'Unit'),
        ('--- CYCLE ---', '', ''),
        ('P_cond',            f"{results['P_cond']:.4f}",       'bar'),
        ('T_cond_sat',        f"{results['T_cond_sat']:.2f}",   '°C'),
        ('P_evap',            f"{results['P_evap']:.4f}",       'bar'),
        ('T_evap',            f"{inp['T_evap_in']:.2f}",        '°C'),
        ('T_dis',             f"{results['T_dis']:.2f}",        '°C'),
        ('T_suction',         f"{results['T_suction']:.2f}",    '°C'),
        ('T_dryer_in',        f"{results['T_dryer_inlet']:.2f}",'°C'),
        ('T_dryer_out',       f"{results['T_dryer_outlet']:.2f}",'°C'),
        ('m_dot',             f"{results['m_dot_kgh']:.4f}",    'kg/h'),
        ('m_dot_gs',          f"{results['m_dot_kgh']/3.6:.4f}",'g/s'),
        ('freq',              f"{results['freq_hz']:.2f}",      'Hz'),
        ('--- PRESSURE DROPS ---', '', ''),
        ('dP_condenser',      f"{results['dP_cond']:.4f}",           'bar'),
        ('dP_discharge_line', f"{results['dP_discharge_line']:.4f}", 'bar'),
        ('dP_liquid_line',    f"{results['dP_liquid_line']:.4f}",    'bar'),
        ('dP_evap_line',      f"{results['dP_evap_line']:.4f}",      'bar'),
        ('dP_suction_line',   f"{results['dP_suction_line']:.4f}",   'bar'),
        ('--- CONDENSER HEAT TRANSFER ---', '', ''),
        ('Q_amb',             f"{results['Q_amb']:.2f}",        'W'),
        ('Q_int_fz',          f"{results['Q_int_fz']:.2f}",     'W'),
        ('Q_int_ff',          f"{results['Q_int_ff']:.2f}",     'W'),
        ('Q_int_total',       f"{results['Q_int_total']:.2f}",  'W'),
        ('Q_cond_model',      f"{results['Q_cond_model']:.2f}", 'W'),
        ('Q_cond_cycle',      f"{results['Q_cond_cycle']:.2f}", 'W'),
        ('--- CABINET + PERFORMANCE ---', '', ''),
        ('Qt_cabinet',        f"{results['Qt']:.2f}",           'W'),
        ('Ref_cap',           f"{results['Ref_cap']:.2f}",      'W'),
        ('W_comp',            f"{results['W_comp']:.2f}",       'W'),
        ('COP',               f"{results['COP']:.3f}",          '-'),
        ('RTR',               f"{results['RTR']*100:.1f}",      '%'),
        ('EC',                f"{results['EC']:.2f}",           'kWh/month'),
    ]
    with open(fp, 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerows(rows)
    print(f"\n  ✔  Results CSV saved: {fp}")


def save_results_txt(results, inp, savedir='.'):
    """Save formatted text summary — easy to copy into PPT."""
    fp = os.path.join(savedir, 'SBS_results_summary.txt')
    lines = [
        "=" * 60,
        "  SBS CONCEALED CONDENSER — STEADY STATE RESULTS",
        f"  T_amb={inp['T_amb']}°C | T_fz={inp['T_fz']}°C | T_ff={inp['T_ff']}°C",
        "=" * 60,
        "",
        "── Cycle ──────────────────────────────────────────────",
        f"  P_cond        = {results['P_cond']:.4f} bar",
        f"  T_cond_sat    = {results['T_cond_sat']:.2f} °C",
        f"  P_evap        = {results['P_evap']:.4f} bar",
        f"  T_evap        = {inp['T_evap_in']:.2f} °C",
        f"  T_dis         = {results['T_dis']:.2f} °C",
        f"  T_suction     = {results['T_suction']:.2f} °C",
        f"  T_dryer_in    = {results['T_dryer_inlet']:.2f} °C",
        f"  T_dryer_out   = {results['T_dryer_outlet']:.2f} °C",
        f"  m_dot         = {results['m_dot_kgh']:.4f} kg/h  ({results['m_dot_kgh']/3.6:.4f} g/s)",
        f"  freq          = {results['freq_hz']:.2f} Hz  ({results['freq_hz']*60:.0f} rpm)",
        "",
        "── Condenser heat transfer ─────────────────────────────",
        f"  Q_amb         = {results['Q_amb']:.2f} W",
        f"  Q_int_fz      = {results['Q_int_fz']:.2f} W",
        f"  Q_int_ff      = {results['Q_int_ff']:.2f} W",
        f"  Q_int_total   = {results['Q_int_total']:.2f} W",
        f"  Q_cond_model  = {results['Q_cond_model']:.2f} W",
        f"  Q_cond_cycle  = {results['Q_cond_cycle']:.2f} W",
        f"  Balance gap   = {abs(results['Q_cond_model']-results['Q_cond_cycle'])/results['Q_cond_cycle']*100:.2f} %",
        "",
        "── Cabinet + Performance ───────────────────────────────",
        f"  Qt_total      = {results['Qt']:.2f} W",
        f"  Ref_cap       = {results['Ref_cap']:.2f} W",
        f"  W_comp        = {results['W_comp']:.2f} W",
        f"  COP           = {results['COP']:.3f}",
        f"  RTR           = {results['RTR']*100:.1f} %",
        f"  EC            = {results['EC']:.2f} kWh/month",
        "=" * 60,
    ]
    with open(fp, 'w') as f:
        f.write('\n'.join(lines))
    print(f"  ✔  Text summary saved: {fp}")


def plot_heat_transfer_breakdown(results, savedir='.'):
    """Bar chart — heat transfer breakdown for PPT Slide 10."""
    labels  = ['Q_amb\n(to ambient)', 'Q_int_fz\n(→ freezer)', 'Q_int_ff\n(→ fresh food)']
    values  = [results['Q_amb'], results['Q_int_fz'], results['Q_int_ff']]
    colors  = ['#E05C5C', '#5B8CDB', '#5BBD8C']

    fig, ax = plt.subplots(figsize=(7, 5))
    bars = ax.bar(labels, values, color=colors, width=0.5, edgecolor='white', linewidth=1.2)
    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 3,
                f'{val:.1f} W', ha='center', va='bottom', fontsize=11, fontweight='bold')
    ax.set_ylabel('Heat Transfer [W]', fontsize=12)
    ax.set_title('SBS Condenser — Heat Transfer Breakdown', fontsize=12, fontweight='bold')
    ax.set_ylim(0, max(values) * 1.20)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.grid(axis='y', alpha=0.3)
    total = sum(values)
    ax.text(0.98, 0.95, f'Q_total = {total:.1f} W', transform=ax.transAxes,
            ha='right', va='top', fontsize=10,
            bbox=dict(boxstyle='round,pad=0.3', facecolor='lightyellow', edgecolor='gray'))
    plt.tight_layout()
    fp = os.path.join(savedir, 'SBS_heat_transfer_breakdown.png')
    plt.savefig(fp, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  ✔  Heat transfer breakdown chart saved: {fp}")


def plot_results_table_image(results, inp, savedir='.'):
    """Render the Slide 10 results table as a PNG image for direct PPT insertion."""
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.axis('off')

    table_data = [
        ['Parameter',       'SBS Value',                            'Unit'],
        ['P_cond',          f"{results['P_cond']:.2f}",             'bar'],
        ['P_evap',          f"{results['P_evap']:.4f}",             'bar'],
        ['T_dis',           f"{results['T_dis']:.1f}",              '°C'],
        ['T_suction',       f"{results['T_suction']:.1f}",          '°C'],
        ['m_dot',           f"{results['m_dot_kgh']:.3f}",          'kg/h'],
        ['freq',            f"{results['freq_hz']:.1f}",            'Hz'],
        ['COP',             f"{results['COP']:.3f}",                '—'],
        ['EC',              f"{results['EC']:.2f}",                 'kWh/month'],
        ['Q_amb',           f"{results['Q_amb']:.1f}",              'W'],
        ['Q_int_fz',        f"{results['Q_int_fz']:.1f}",           'W'],
        ['Q_int_ff',        f"{results['Q_int_ff']:.1f}",           'W'],
        ['W_comp',          f"{results['W_comp']:.1f}",             'W'],
    ]

    col_widths = [0.38, 0.32, 0.30]
    t = ax.table(cellText=table_data[1:], colLabels=table_data[0],
                 cellLoc='center', loc='center', colWidths=col_widths)
    t.auto_set_font_size(False)
    t.set_fontsize(11)
    t.scale(1, 1.6)

    for (row, col), cell in t.get_celld().items():
        if row == 0:
            cell.set_facecolor('#C00000')
            cell.set_text_props(color='white', fontweight='bold')
        elif row % 2 == 0:
            cell.set_facecolor('#F5F5F5')
        cell.set_edgecolor('#CCCCCC')

    ax.set_title('SBS — Steady State Results Table', fontsize=13,
                 fontweight='bold', pad=12)
    plt.tight_layout()
    fp = os.path.join(savedir, 'SBS_results_table.png')
    plt.savefig(fp, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  ✔  Results table image saved: {fp}")


if __name__ == "__main__":

    SAVE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "VCRS_results")
    os.makedirs(SAVE, exist_ok=True)

    # ── Collect inputs ────────────────────────────────────────────────────
    inp = collect_inputs()

    # ── Run full steady-state solution ────────────────────────────────────
    results = run_full_system(inp, verbose=True)

    # ── Save all outputs ──────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("  SAVING OUTPUT FILES → VCRS_results/")
    print("=" * 70)

    # 1. P-h diagram  (main physics visual for PPT Slide 10)
    plot_ph_diagram(results, inp, savedir=SAVE)

    # 2. Heat transfer breakdown bar chart  (PPT Slide 10)
    plot_heat_transfer_breakdown(results, savedir=SAVE)

    # 3. Results table as PNG  (PPT Slide 10 — insert directly)
    plot_results_table_image(results, inp, savedir=SAVE)

    # 4. CSV with all values  (reference / parametric sweep input)
    save_results_csv(results, inp, savedir=SAVE)

    # 5. Plain text summary  (copy-paste into PPT or handover doc)
    save_results_txt(results, inp, savedir=SAVE)

    print("\n" + "=" * 70)
    print("  OUTPUT FILES IN VCRS_results/ :")
    print("    ph_diagram_SBS_VCRS.png          ← P-h diagram")
    print("    SBS_heat_transfer_breakdown.png  ← Q_amb / Q_int_fz / Q_int_ff bar chart")
    print("    SBS_results_table.png            ← results table (insert into PPT slide 10)")
    print("    SBS_results_summary.csv          ← all values (open in Excel)")
    print("    SBS_results_summary.txt          ← plain text copy for PPT")
    print("=" * 70)
    print("\n  ── Notes ────────────────────────────────────────────")
    print("  All three files must be in the SAME folder:")
    print("    VCRS_Coupling_SBS.py")
    print("    condenser_side_by_side.py")
    print("    heat_load_SBS.py")
    print("  Increase N_cells_per_pass to 200 in run_condenser_model()")
    print("  for higher accuracy final run.")
