"""
Hot-Wall Concealed Condenser Thermal Model — SIDE BY SIDE
==========================================================
Cabinet type : Side by Side (freezer full height on LEFT, fresh food on RIGHT)
Condenser : Concealed on back wall + left side wall + right side wall
Tube routing : Walls in series (back → left → right), vertical passes on each wall
Tape : Aluminium tape only

Based on:
Espíndola (2017) M.Eng. thesis, UFSC
Espíndola et al., Int. J. Refrigeration 110 (2020)

REQUIRES: pip install CoolProp numpy matplotlib

Key physics:
- Churchill-Chu natural convection (side walls), McAdams (top wall)
- Two-phase HTC: Shah (vertical) or Chato-Shah (horizontal, Froude check)
- Pressure drop: Lockhart-Martinelli + gravitational (Zivi void fraction)
- Stable transfer-matrix fin solver with asymptotic large-pL treatment
- A-face heat path attribution (tape / contact / cavity)

T_int assignment per pass:
LEFT wall → all passes face FREEZER → T_int = T_fz for all cells
RIGHT wall → all passes face FRESH FOOD → T_int = T_ff for all cells
BACK wall → each pass is explicitly tagged 'freezer' or 'fresh_food'
based on its lateral position on the back wall
(set 'side' key in each pass dict below)
"""

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import os
import sys

# ── CoolProp — mandatory ────────────────────────────────────────────────────
try:
    from CoolProp.CoolProp import PropsSI
    print("✔ CoolProp loaded.")
except ImportError:
    print("✘ CoolProp not found. Install with: pip install CoolProp")
    sys.exit(1)

FLUID = 'IsoButane' # R600a

# ═══════════════════════════════════════════════════════════════════════════════
# Thermophysical helpers
# ═══════════════════════════════════════════════════════════════════════════════

def T_sat_from_P(P_bar):
    return PropsSI('T','P',P_bar*1e5,'Q',0.5,FLUID) - 273.15

def hf_from_T(T_C):
    return PropsSI('H','T',T_C+273.15,'Q',0,FLUID)

def hg_from_T(T_C):
    return PropsSI('H','T',T_C+273.15,'Q',1,FLUID)

def cpl_from_T(T_C):
    return PropsSI('C','T',T_C+273.15,'Q',0,FLUID)

def cpv_from_T(T_C):
    return PropsSI('C','T',T_C+273.15,'Q',1,FLUID)

def compute_enthalpy(T_C, P_bar):
    T_K=T_C+273.15; P_Pa=P_bar*1e5
    T_s=T_sat_from_P(P_bar)
    if T_C > T_s+0.2: return PropsSI('H','T',T_K,'P',P_Pa,FLUID)
    elif T_C < T_s-0.2: return PropsSI('H','T',T_K,'P',P_Pa,FLUID)
    else: return PropsSI('H','P',P_Pa,'Q',0.5,FLUID)

def _liquid_props(T_sat_C):
    T_K=T_sat_C+273.15
    return (PropsSI('V','T',T_K,'Q',0,FLUID), PropsSI('L','T',T_K,'Q',0,FLUID),
            PropsSI('C','T',T_K,'Q',0,FLUID), PropsSI('D','T',T_K,'Q',0,FLUID))

def _vapor_props(T_sat_C):
    T_K=T_sat_C+273.15
    return (PropsSI('V','T',T_K,'Q',1,FLUID), PropsSI('L','T',T_K,'Q',1,FLUID),
            PropsSI('C','T',T_K,'Q',1,FLUID), PropsSI('D','T',T_K,'Q',1,FLUID))


# ═══════════════════════════════════════════════════════════════════════════════
# Cabinet & condenser geometry ← FILL IN YOUR VALUES BELOW
# ═══════════════════════════════════════════════════════════════════════════════

TAPES = {
        'Al': {'w_t': 50e-3, 't_t': 50e-6, 't_ad': 40e-6, 'k_t': 170.0, 'k_ad': 0.2},
}

TUBES = {
        # Add or modify tube types as needed
        # key : {'k_tb': [W/mK], 'D_ex': [m], 'D_in': [m]}
        1: {'k_tb': 50.0, 'D_ex': 4.76e-3, 'D_in': 3.56e-3},
        2: {'k_tb': 50.0, 'D_ex': 4.00e-3, 'D_in': 3.00e-3},
}

CABINET = {
    # ── Outer cabinet dimensions ──────────────────────────────────────────
    # Total cabinet = freezer side + fresh food side combined
    'H': 1.720, # total cabinet outer height [m]
    'W': 0.905, # total cabinet outer width [m]
    # (freezer W_outer 394mm + fresh food W_outer 511mm = 905mm
    'D': 0.610, # total cabinet outer depth [m]

    # ── Outer sheet ───────────────────────────────────────────────────────
    't_os': 0.5e-3, # outer sheet thickness [m]
    'k_os': 50.0, # outer sheet conductivity [W/mK]

    # ── Foam insulation ───────────────────────────────────────────────────
    'k_pu': 0.019, # foam thermal conductivity [W/mK]

    # Foam thickness under condenser tube per compartment side:
    # Back wall — freezer side
    't_pu_fz_back': 60e-3, # TODO: replace — freezer back foam thickness [m]
    # (from VS6: f_back_thickness = 60mm)
    # Back wall — fresh food side
    't_pu_ff_back': 38e-3, # TODO: replace — fresh food back foam thickness [m]
    # (from VS6: r_back_thickness = 38mm)
    # Left wall — freezer side only
    't_pu_fz_left': 50e-3, # TODO: replace — freezer left foam thickness [m]
    # (from VS6: f_left_side_thickness = 50mm)
    # Right wall — fresh food side only
    't_pu_ff_right': 40e-3, # TODO: replace — fresh food right foam thickness [m]
    # (from VS6: r_right_side_thickness = 40mm)

    # ── Compartment temperatures ──────────────────────────────────────────
    'T_fz': -21.0, # freezer target temperature [°C]
    'T_ff': 3.0, # fresh food target temperature [°C]
}

# ── Condenser wall definitions ───────────────────────────────────────────────
# Tube is routed in series: back wall → left wall → right wall.
# Each wall has a list of passes. Each pass is one vertical tube run.
#
# Pass dictionary keys:
# 'L' : tube length for this pass [m] ← TODO: fill in
# 'dy' : tube pitch for this pass [m] ← TODO: fill in
# 'side' : 'freezer' or 'fresh_food' ← TODO: fill in
# (BACK wall only — determines which compartment
# this vertical pass faces laterally)
# Left wall passes → always 'freezer' (set automatically)
# Right wall passes → always 'fresh_food' (set automatically)

WALLS = [
    {
        'name': 'back',
        'tube': 1, # TODO: replace — tube type key from TUBES dict
        'tape': 'Al',
        'is_top_wall': False,
        'passes': [
            # TODO: replace all L, dy, side values with actual geometry.
            # 'side' must be 'freezer' or 'fresh_food' for each pass
            # depending on which lateral zone of the back wall the pass is in.
            # Example structure shown — add or remove passes as needed:
            {'L': 1.500, 'dy': 0.062, 'side': 'freezer'}, # pass 1
            {'L': 1.500, 'dy': 0.062, 'side': 'freezer'}, # pass 2
            {'L': 1.500, 'dy': 0.062, 'side': 'freezer'}, # pass 3
            {'L': 1.500, 'dy': 0.062, 'side': 'freezer'}, # pass 4
            {'L': 1.500, 'dy': 0.062, 'side': 'freezer'}, # pass 5
            {'L': 1.500, 'dy': 0.062, 'side': 'fresh_food'}, # pass 6
            {'L': 1.500, 'dy': 0.062, 'side': 'fresh_food'}, # pass 7
            {'L': 1.500, 'dy': 0.062, 'side': 'fresh_food'}, # pass 8
            {'L': 1.500, 'dy': 0.062, 'side': 'fresh_food'}, # pass 9
            {'L': 1.500, 'dy': 0.062, 'side': 'fresh_food'}, # pass 10
        ],
    },
    {
        'name': 'left',
        'tube': 1, # TODO: replace if different tube on this wall
        'tape': 'Al',
        'is_top_wall': False,
        # Left wall is entirely freezer side — no 'side' key needed,
        # assigned automatically in run_condenser
        'passes': [
            # TODO: replace all L, dy values with actual geometry
            {'L': 1.5, 'dy': 0.057},
            {'L': 1.5, 'dy': 0.057},
            {'L': 1.5, 'dy': 0.057},
            {'L': 1.5, 'dy': 0.057},
            {'L': 1.5, 'dy': 0.057},
            {'L': 1.5, 'dy': 0.057},
            {'L': 1.5, 'dy': 0.057},
        ],
    },
    {
        'name': 'right',
        'tube': 1, # TODO: replace if different tube on this wall
        'tape': 'Al',
        'is_top_wall': False,
        # Right wall is entirely fresh food side — no 'side' key needed,
        # assigned automatically in run_condenser
        'passes': [
            # TODO: replace all L, dy values with actual geometry
            {'L': 1.5, 'dy': 0.040},
            {'L': 1.5, 'dy': 0.040},
            {'L': 1.5, 'dy': 0.040},
            {'L': 1.5, 'dy': 0.040},
            {'L': 1.5, 'dy': 0.040},
            {'L': 1.5, 'dy': 0.040},
            {'L': 1.5, 'dy': 0.040},
            {'L': 1.5, 'dy': 0.040},
            {'L': 1.5, 'dy': 0.040},
            {'L': 1.5, 'dy': 0.040},
            {'L': 1.5, 'dy': 0.040},
            {'L': 1.5, 'dy': 0.040},
        ],
    },
]

# ── Operating conditions ─────────────────────────────────────────────────────
# These are filled per simulation run — see run_condenser() call at the bottom.
# T_amb : ambient temperature [°C]
# P_cond : condensing pressure [bar]
# T_in : refrigerant inlet temperature [°C] (superheated vapour)
# m_dot : mass flow rate [kg/h]


# ═══════════════════════════════════════════════════════════════════════════════
# Heat transfer correlations
# ═══════════════════════════════════════════════════════════════════════════════

def h_ext_combined(T_s_C, T_amb_C, H_char, is_top_wall=False):
    dT = max(abs(T_s_C-T_amb_C), 0.1)
    T_f = (T_s_C+T_amb_C)/2.0
    T_sK=T_s_C+273.15; T_aK=T_amb_C+273.15
    beta=1.0/(T_f+273.15)
    nu=1.6e-5; k_air=0.026; alpha=2.25e-5; Pr=nu/alpha
    Ra=max(9.81*beta*dT*H_char**3/(nu*alpha), 1.0)
    if is_top_wall:
        Nu=0.54*Ra**0.25 if Ra<1e7 else 0.15*Ra**(1.0/3.0)
    else:
        Nu=(0.825+0.387*Ra**(1.0/6.0)/
            (1.0+(0.492/Pr)**(9.0/16.0))**(8.0/27.0))**2
    h_conv=max(Nu*k_air/H_char, 1.0)
    sigma=5.67e-8
    h_rad=0.98*sigma*(T_sK**2+T_aK**2)*(T_sK+T_aK)
    return h_conv+h_rad


def h_ref_internal(m_dot, D_in, T_r, P_bar, quality, is_horizontal=False):
    T_s=T_sat_from_P(P_bar)
    if quality is not None and 0.0 < quality < 1.0:
        mu_l,k_l,cp_l,rho_l=_liquid_props(T_s)
        mu_v,k_v,cp_v,rho_v=_vapor_props(T_s)
        x=quality; A_cs=np.pi/4.0*D_in**2; G=m_dot/A_cs
        Pr_l=cp_l*mu_l/k_l; Re_l=max(G*D_in/mu_l,100.0)
        h_lo=0.023*Re_l**0.8*Pr_l**0.4*k_l/D_in
        P_crit=PropsSI('Pcrit',FLUID)/1e5; P_red=P_bar/P_crit
        h_shah=h_lo*((1-x)**0.8+3.8*x**0.76*(1-x)**0.04/max(P_red**0.38,0.01))
        if not is_horizontal: return max(h_shah,50.0)
        if G > 500:           return max(h_shah,50.0)
        Xtt=max((rho_v/rho_l)**0.5*(mu_l/mu_v)**0.1*((1-x)/max(x,1e-6))**0.9,1e-8)
        Ga=max(9.81*rho_l*(rho_l-rho_v)*D_in**3/mu_l**2,1.0)
        Re_lo=G*D_in*(1-x)/mu_l
        Fr_num=(0.025*Re_lo**1.59 if Re_lo<=1250 else 1.26*Re_lo**1.04)*(1+1.09*Xtt**0.039)
        Fr_mod=Fr_num/(Xtt*max(Ga,1.0)**0.5)
        if Fr_mod > 20: return max(h_shah,50.0)
        h_lv=hg_from_T(T_s)-hf_from_T(T_s); dT_w=0.5
        h_lv_p=h_lv+0.68*cp_l*dT_w
        h_strat=(0.728*(1+((1-x)/max(x,1e-6))**0.75*(rho_v/rho_l)**(2.0/3.0))**(-0.75)*
                (k_l**3*rho_l*(rho_l-rho_v)*9.81*h_lv_p/(mu_l*max(dT_w,0.01)*D_in))**0.25)
        return max(h_strat,50.0)
    else:
        if quality is not None and quality<=0.0:
            mu_f,k_f,cp_f,_=_liquid_props(T_s)
        else:
            mu_f,k_f,cp_f,_=_vapor_props(T_s)
        Pr_f=cp_f*mu_f/k_f; A_cs=np.pi/4.0*D_in**2; G=m_dot/A_cs
        Re=max(G*D_in/mu_f,100.0)
        if Re<2300: Nu=4.36
        else:
            f=(0.790*np.log(Re)-1.64)**(-2)
            Nu=max((f/8)*(Re-1000)*Pr_f/(1.0+12.7*(f/8)**0.5*(Pr_f**(2.0/3.0)-1.0)),4.36)
        return Nu*k_f/D_in


def pressure_drop_cell(m_dot, D_in, T_r, P_bar, quality, dz, theta_rad=0.0):
    T_s=T_sat_from_P(P_bar); A_cs=np.pi/4.0*D_in**2; G=m_dot/A_cs
    if quality is not None and 0.0 < quality < 1.0:
        x=quality
        mu_l,_,_,rho_l=_liquid_props(T_s); mu_v,_,_,rho_v=_vapor_props(T_s)
        omega=(1.0+(1-x)/max(x,1e-6)*(rho_v/rho_l)**(2.0/3.0))**(-1)
        rho_tp=omega*rho_v+(1-omega)*rho_l
        dP_gr=-rho_tp*9.81*dz*np.sin(theta_rad)
        Re_l=G*D_in*(1-x)/mu_l; Re_v=G*D_in*x/mu_v
        f_l=16.0/max(Re_l,10) if Re_l<2000 else 0.079*max(Re_l,10)**(-0.25)
        f_v=16.0/max(Re_v,10) if Re_v<2000 else 0.079*max(Re_v,10)**(-0.25)
        dPdz_l=2.0*f_l*G**2*(1-x)**2/(rho_l*D_in)
        dPdz_v=2.0*f_v*G**2*x**2/(rho_v*D_in)
        X2=max(dPdz_l/max(dPdz_v,1e-10),1e-10)
        C=5 if Re_l<2300 and Re_v<2300 else \
        (10 if Re_l>=2300 and Re_v<2300 else
        (12 if Re_l<2300 and Re_v>=2300 else 20))
        phi2_l=1.0+C/max(X2**0.5,1e-6)+1.0/max(X2,1e-10)
        return -dPdz_l*phi2_l*dz + dP_gr
    else:
        if quality is not None and quality<=0:
            mu_f,_,_,rho_f=_liquid_props(T_s)
        else:
            mu_f,_,_,rho_f=_vapor_props(T_s)
        Re=max(G*D_in/mu_f,100.0)
        f=64.0/max(Re,10) if Re<=2300 else (0.790*np.log(max(Re,100))-1.64)**(-2)
        dP_fr=-f*dz/D_in*G**2/(2.0*rho_f)
        dP_gr=-rho_f*9.81*dz*np.sin(theta_rad)
        return dP_gr+dP_fr


# ═══════════════════════════════════════════════════════════════════════════════
# Fin solver
# ═══════════════════════════════════════════════════════════════════════════════

def _propagate_fin(sections):
    n=len(sections)
    alpha=np.zeros(n); gamma=np.zeros(n); beta=np.zeros(n); delta=np.zeros(n)
    alpha[0]=1.0
    for k in range(n-1):
        p,Ti,L=sections[k]; p_n,Ti_n=sections[k+1][0],sections[k+1][1]
        pL=p*L
        if pL>50.0:
            alpha[k+1]=0.0; gamma[k+1]=Ti-Ti_n; beta[k+1]=0.0; delta[k+1]=0.0
        else:
            ch=np.cosh(pL); sh=np.sinh(pL)
            alpha[k+1]=alpha[k]*ch+beta[k]*sh
            gamma[k+1]=gamma[k]*ch+delta[k]*sh+(Ti-Ti_n)
            r=p/p_n
            beta[k+1]=r*(alpha[k]*sh+beta[k]*ch)
            delta[k+1]=r*(gamma[k]*sh+delta[k]*ch)
    p_last,_,L_last=sections[-1]
    th=np.tanh(p_last*L_last)
    lhs=alpha[-1]*th+beta[-1]
    rhs=-(gamma[-1]*th+delta[-1])
    A1=rhs/lhs if abs(lhs)>1e-30 else 0.0
    return [v for k in range(n) for v in (alpha[k]*A1+gamma[k], beta[k]*A1+delta[k])]


def _sec_avg(A,B,p,Tinf,L,is_last=False):
    pL=p*L
    if pL<1e-12: return A+Tinf
    if is_last: return A*np.tanh(pL)/pL+Tinf
    if pL>50.0: return Tinf
    return A*np.sinh(pL)/pL+B*(np.cosh(pL)-1.0)/pL+Tinf


def _Q_sec(A,B,p,Tinf,L,Tn,Rpp,dz,is_last=False):
    pL=p*L
    if pL<1e-12: return (Tinf-Tn)*dz/Rpp*L
    if is_last: integral=A*np.tanh(pL)/p+Tinf*L
    elif pL>50.0: integral=Tinf*L
    else: integral=A*np.sinh(pL)/p+B*(np.cosh(pL)-1.0)/p+Tinf*L
    return (integral-Tn*L)*dz/Rpp


# ═══════════════════════════════════════════════════════════════════════════════
# Single-cell solver
# ═══════════════════════════════════════════════════════════════════════════════

def solve_cell(T_r,T_amb,T_int,m_dot,P_bar,quality,
                tape_props,tube_props,dz,dy,t_pu,
                h_amb_side,h_amb_top,is_top,
                R_ct=1e-4,is_horiz=False,verbose=False,x_osI_m=None):
    D_ex=tube_props['D_ex']; D_in=tube_props['D_in']; k_tb=tube_props['k_tb']
    k_t=tape_props['k_t']; t_t=tape_props['t_t']
    t_ad=tape_props['t_ad']; k_ad=tape_props['k_ad']; w_t=tape_props['w_t']
    k_os=CABINET['k_os']; t_os=CABINET['t_os']; k_pu=CABINET['k_pu']
    A_t=t_t*dz; A_os=t_os*dz
    h_r=h_ref_internal(m_dot,D_in,T_r,P_bar,quality,is_horiz)
    h_amb=h_amb_top if is_top else h_amb_side
    h_c=2.0; R_ad=t_ad/k_ad
    x_tI=np.pi*D_ex/4.0; x_tII=x_tI+D_ex/2.0; x_tIII=w_t/2.0
    x_osI=x_osI_m if x_osI_m is not None else 0.5e-3
    x_osII=D_ex/2.0; x_osIII=x_osII+(x_tIII-x_tII); x_osIV=dy/2.0
    L_tI=max(x_tI,1e-6); L_tII=max(x_tII-x_tI,1e-6); L_tIII=max(x_tIII-x_tII,1e-6)
    L_osI=max(x_osI,1e-6); L_osII=max(x_osII-x_osI,1e-6)
    L_osIII=max(x_osIII-x_osII,1e-6); L_osIV=max(x_osIV-x_osIII,1e-6)
    tI_RA=t_pu/k_pu; tI_RB=1.0/h_r+R_ad
    tII_RA=t_pu/k_pu; tII_RB=1.0/h_c
    tIII_RA=t_pu/k_pu; tIII_RB=R_ad
    oI_RA=1.0/h_r+R_ct; oI_RB=1.0/h_amb
    oII_RA=1.0/h_c; oII_RB=1.0/h_amb
    oIII_RA=(1e6 if k_t<=1e-6 else R_ad); oIII_RB=1.0/h_amb
    oIV_RA=t_pu/k_pu; oIV_RB=1.0/h_amb
    t_tb=(D_ex-D_in)/2.0
    dQc_K=0.25*np.pi*D_ex*dz/(1.0/h_r+t_tb/k_tb+1.0/h_c)

    def sp(RA,RB,TA,TB,kf,Af):
        if kf<=0:
            denom=(1.0/RA+1.0/RB)
            Tinf=(TA/RA+TB/RB)/denom if denom>1e-30 else (TA+TB)/2.0
            return 1e10,Tinf
        p2=(1.0/RA+1.0/RB)*dz/(kf*Af)
        p=np.sqrt(max(p2,1e-20))
        Tinf=((TA/RA+TB/RB)*dz/(kf*Af)/max(p2,1e-30)
            if p2>1e-30 else (TA+TB)/2.0)
        return p,Tinf

    T_c=(T_r+T_amb)/2.0; T_t3=(T_r+T_amb)/2.0; T_os3=(T_r+T_amb)/2.0
    for it in range(350):
        ptI,TiI =sp(tI_RA, tI_RB, T_int,T_r, k_t,A_t)
        ptII,TiII =sp(tII_RA,tII_RB, T_int,T_c, k_t,A_t)
        ptIII,TiIII=sp(tIII_RA,tIII_RB,T_int,T_os3,k_t,A_t)
        poI,ToI =sp(oI_RA, oI_RB, T_r, T_amb,k_os,A_os)
        poII,ToII =sp(oII_RA,oII_RB, T_c, T_amb,k_os,A_os)
        poIII,ToIII=sp(oIII_RA,oIII_RB,T_t3,T_amb,k_os,A_os)
        poIV,ToIV =sp(oIV_RA,oIV_RB, T_int,T_amb,k_os,A_os)
        Ct=_propagate_fin([(ptI,TiI,L_tI),(ptII,TiII,L_tII),(ptIII,TiIII,L_tIII)])
        Co=_propagate_fin([(poI,ToI,L_osI),(poII,ToII,L_osII),
                            (poIII,ToIII,L_osIII),(poIV,ToIV,L_osIV)])
        T_t3_n =_sec_avg(Ct[4],Ct[5],ptIII,TiIII,L_tIII,is_last=True)
        T_os3_n=_sec_avg(Co[4],Co[5],poIII,ToIII,L_osIII)
        dQ_tIIB=_Q_sec(Ct[2],Ct[3],ptII,TiII,L_tII,T_c,1.0/h_c,dz)
        dQ_oIIA=_Q_sec(Co[2],Co[3],poII,ToII,L_osII,T_c,1.0/h_c,dz)
        T_c_n=T_r+(dQ_tIIB+dQ_oIIA)/max(dQc_K,1e-8)
        T_c_n=np.clip(T_c_n,T_amb,T_r)
        err=max(abs(T_c_n-T_c),abs(T_t3_n-T_t3),abs(T_os3_n-T_os3))
        if err<0.001:
            T_c=T_c_n; T_t3=T_t3_n; T_os3=T_os3_n; break
        w=0.35
        T_c=(1-w)*T_c+w*T_c_n; T_t3=(1-w)*T_t3+w*T_t3_n; T_os3=(1-w)*T_os3+w*T_os3_n

    ptI,TiI =sp(tI_RA, tI_RB, T_int,T_r, k_t,A_t)
    ptII,TiII =sp(tII_RA,tII_RB, T_int,T_c, k_t,A_t)
    ptIII,TiIII=sp(tIII_RA,tIII_RB,T_int,T_os3,k_t,A_t)
    poI,ToI =sp(oI_RA, oI_RB, T_r, T_amb,k_os,A_os)
    poII,ToII =sp(oII_RA,oII_RB, T_c, T_amb,k_os,A_os)
    poIII,ToIII=sp(oIII_RA,oIII_RB,T_t3,T_amb,k_os,A_os)
    poIV,ToIV =sp(oIV_RA,oIV_RB, T_int,T_amb,k_os,A_os)
    Ct=_propagate_fin([(ptI,TiI,L_tI),(ptII,TiII,L_tII),(ptIII,TiIII,L_tIII)])
    Co=_propagate_fin([(poI,ToI,L_osI),(poII,ToII,L_osII),
                        (poIII,ToIII,L_osIII),(poIV,ToIV,L_osIV)])

    dQ_tIA =_Q_sec(Ct[0],Ct[1],ptI, TiI, L_tI, T_int,tI_RA, dz)
    dQ_tIIA =_Q_sec(Ct[2],Ct[3],ptII, TiII, L_tII, T_int,tII_RA,dz)
    dQ_tIIIA=_Q_sec(Ct[4],Ct[5],ptIII,TiIII,L_tIII,T_int,tIII_RA,dz,is_last=True)
    dQ_oIB =_Q_sec(Co[0],Co[1],poI, ToI, L_osI, T_amb,oI_RB, dz)
    dQ_oIIB =_Q_sec(Co[2],Co[3],poII, ToII, L_osII, T_amb,oII_RB,dz)
    dQ_oIIIB=_Q_sec(Co[4],Co[5],poIII,ToIII,L_osIII,T_amb,oIII_RB,dz)
    dQ_oIVB =_Q_sec(Co[6],Co[7],poIV, ToIV, L_osIV, T_amb,oIV_RB,dz,is_last=True)
    dQ_oIVA =_Q_sec(Co[6],Co[7],poIV, ToIV, L_osIV, T_int,oIV_RA,dz,is_last=True)

    dQ_amb=2.0*(dQ_oIB+dQ_oIIB+dQ_oIIIB+dQ_oIVB)
    dQ_int=2.0*(dQ_tIA+dQ_tIIA+dQ_tIIIA+dQ_oIVA)

    dQ_oIA =_Q_sec(Co[0],Co[1],poI,ToI,L_osI,T_r,oI_RA,dz)
    dQ_oIIA=_Q_sec(Co[2],Co[3],poII,ToII,L_osII,T_c,oII_RA,dz)
    dQ_tape=2.0*abs(_Q_sec(Ct[4],Ct[5],ptIII,TiIII,L_tIII,T_os3,tIII_RB,dz,is_last=True))
    dQ_ct =2.0*abs(dQ_oIA)
    dQ_cav =2.0*abs(dQ_oIIA)
    total_paths=dQ_tape+dQ_ct+dQ_cav
    if total_paths>1e-12:
        scale=dQ_amb/total_paths
        dQ_tape*=scale; dQ_ct*=scale; dQ_cav*=scale
    return abs(dQ_amb),abs(dQ_int),dQ_tape,dQ_ct,dQ_cav


# ═══════════════════════════════════════════════════════════════════════════════
# Full condenser simulation — wall by wall, pass by pass
# ═══════════════════════════════════════════════════════════════════════════════

def run_condenser(T_amb: float, P_cond: float, T_in: float, m_dot_kgh: float,
                    N_cells_per_pass: int = 200,
                    R_contact: float = 1e-4,
                    k_tape: float = None,
                    x_osI_m: float = None,
                    verbose_cells: bool = False) -> dict:
    """
    Simulate full condenser marching pass-by-pass across all three walls.
    Refrigerant enters hot at back wall pass[0] and exits at right wall last pass.

    T_int per pass:
        back wall → determined by 'side' key in pass dict
        left wall → always freezer
        right wall → always fresh food

    Foam thickness per pass:
        back wall freezer passes → CABINET['t_pu_fz_back']
        back wall ff passes → CABINET['t_pu_ff_back']
        left wall → CABINET['t_pu_fz_left']
        right wall → CABINET['t_pu_ff_right']

    Returns dict:
        Q_total, Q_amb, Q_int, Q_tape, Q_contact, Q_cavity, dP_total_bar
        Q_int_fz : interior heat leak into FREEZER compartment [W]
        Q_int_ff : interior heat leak into FRESH FOOD compartment [W]
        per_wall : dict of per-wall Q_amb, Q_int_fz, Q_int_ff
    """
    m_dot = m_dot_kgh/3600.0
    T_sat = T_sat_from_P(P_cond)
    h_f = hf_from_T(T_sat); h_g = hg_from_T(T_sat)
    cp_v = cpv_from_T(T_sat); cp_l = cpl_from_T(T_sat)
    h_current= h_g+cp_v*(T_in-T_sat)
    P_current= P_cond

    T_fz=CABINET['T_fz']; T_ff=CABINET['T_ff']

    # External HTC
    T_surf_est = T_amb+12.0
    H_char_side= CABINET['H']
    H_char_top = (CABINET['D']*CABINET['W'])/(2.0*(CABINET['D']+CABINET['W']))
    h_side=h_ext_combined(T_surf_est,T_amb,H_char_side,is_top_wall=False)
    h_top =h_ext_combined(T_surf_est,T_amb,H_char_top, is_top_wall=True)

    Q_amb=0.0; Q_int=0.0; Q_tape=0.0; Q_ct=0.0; Q_cav=0.0
    Q_int_fz=0.0; Q_int_ff=0.0
    dP_total=0.0
    per_wall={}

    for wall in WALLS:
        wname = wall['name']
        tube = TUBES[wall['tube']]
        tape = dict(TAPES[wall['tape']])
        if k_tape is not None:
            tape['k_t'] = k_tape
        is_top_wall= wall['is_top_wall']

        w_Q_amb=0.0; w_Q_int_fz=0.0; w_Q_int_ff=0.0

        for pass_idx, pas in enumerate(wall['passes']):
            L_pass = pas['L']
            dy = pas['dy']
            dz = L_pass/N_cells_per_pass

            # ── Determine T_int and t_pu based on wall name ───────────────
            if wname == 'back':
                # 'side' key must be set explicitly in each back wall pass
                side = pas['side'] # 'freezer' or 'fresh_food'
                if side == 'freezer':
                    T_int = T_fz
                    t_pu = CABINET['t_pu_fz_back']
                else:
                    T_int = T_ff
                    t_pu = CABINET['t_pu_ff_back']
            elif wname == 'left':
                # Left wall is entirely freezer
                T_int = T_fz
                t_pu = CABINET['t_pu_fz_left']
            else:
                # Right wall is entirely fresh food
                T_int = T_ff
                t_pu = CABINET['t_pu_ff_right']

            is_horiz = is_top_wall

            for j in range(N_cells_per_pass):
                if h_current > h_g:
                    quality=None; T_r=T_sat+(h_current-h_g)/cp_v
                elif h_current < h_f:
                    quality=0.0; T_r=T_sat-(h_f-h_current)/cp_l
                else:
                    quality=(h_current-h_f)/max(h_g-h_f,1.0); T_r=T_sat

                dQa,dQi,dQt,dQc,dQcv = solve_cell(
                    T_r,T_amb,T_int,m_dot,P_current,quality,
                    tape,tube,dz,dy,t_pu,
                    h_side,h_top,is_top_wall,
                    R_ct=R_contact,is_horiz=is_horiz,x_osI_m=x_osI_m)

                theta=0.0 if is_horiz else \
                        (np.pi/2.0 if pass_idx%2==0 else 3.0*np.pi/2.0)
                dP=pressure_drop_cell(m_dot,tube['D_in'],T_r,
                                        P_current,quality,dz,theta)
                P_current+=dP/1e5
                dP_total +=dP

                Q_amb+=dQa; Q_int+=dQi
                Q_tape+=dQt; Q_ct+=dQc; Q_cav+=dQcv
                w_Q_amb+=dQa

                if T_int == T_fz:
                    w_Q_int_fz+=dQi; Q_int_fz+=dQi
                else:
                    w_Q_int_ff+=dQi; Q_int_ff+=dQi

                h_current-=(dQa+dQi)/m_dot

        per_wall[wname]={'Q_amb':w_Q_amb,
        'Q_int_fz':w_Q_int_fz,
        'Q_int_ff':w_Q_int_ff}

    return {
    'Q_total': Q_amb+Q_int,
    'Q_amb': Q_amb,
    'Q_int': Q_int,
    'Q_int_fz': Q_int_fz,
    'Q_int_ff': Q_int_ff,
    'Q_tape': Q_tape,
    'Q_contact': Q_ct,
    'Q_cavity': Q_cav,
    'dP_total_bar': abs(dP_total)/1e5,
    'per_wall': per_wall,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# Entry point
# ═══════════════════════════════════════════════════════════════════════════════

def get_input(prompt, default):
    """Ask user for input, return default if blank."""
    val = input(f"  {prompt} [default: {default}]: ").strip()
    if not val:
        return default
    try:
        return type(default)(val)
    except ValueError:
        return default


if __name__ == "__main__":

    print("\n" + "=" * 70)
    print("  SIDE BY SIDE CONCEALED CONDENSER MODEL")
    print("=" * 70)

    print("\n### Cabinet Temperatures ###")
    CABINET['T_fz'] = get_input("Freezer target temperature T_fz [°C]",  -21.0)
    CABINET['T_ff'] = get_input("Fresh food target temperature T_ff [°C]",  3.0)

    print("\n### Cabinet Geometry ###")
    CABINET['H'] = get_input("Cabinet outer height H [m]",   1.720)
    CABINET['W'] = get_input("Cabinet outer width W [m]",    0.905)
    CABINET['D'] = get_input("Cabinet outer depth D [m]",    0.610)

    print("\n### Outer Sheet ###")
    CABINET['t_os'] = get_input("Outer sheet thickness t_os [mm]", 0.5) * 1e-3
    CABINET['k_os'] = get_input("Outer sheet conductivity k_os [W/mK]", 50.0)

    print("\n### Foam Properties ###")
    CABINET['k_pu']        = get_input("Foam conductivity k_pu [W/mK]",              0.019)
    CABINET['t_pu_fz_back']= get_input("Foam thickness — freezer back wall [mm]",    60.0) * 1e-3
    CABINET['t_pu_ff_back']= get_input("Foam thickness — fresh food back wall [mm]", 38.0) * 1e-3
    CABINET['t_pu_fz_left']= get_input("Foam thickness — freezer left wall [mm]",    50.0) * 1e-3
    CABINET['t_pu_ff_right']= get_input("Foam thickness — fresh food right wall [mm]",40.0) * 1e-3

    print("\n### Tube Selection ###")
    print("  Available tubes:")
    for k, v in TUBES.items():
        print(f"    {k}: D_ex={v['D_ex']*1000:.2f}mm  D_in={v['D_in']*1000:.2f}mm  k={v['k_tb']}W/mK")
    tube_back  = get_input("Tube type for back wall",  1)
    tube_left  = get_input("Tube type for left wall",  1)
    tube_right = get_input("Tube type for right wall", 1)
    WALLS[0]['tube'] = tube_back
    WALLS[1]['tube'] = tube_left
    WALLS[2]['tube'] = tube_right

    print("\n### Operating Conditions ###")
    T_amb     = get_input("Ambient temperature T_amb [°C]",          43.0)
    P_cond    = get_input("Condensing pressure P_cond [bar]",          6.5)
    T_in      = get_input("Refrigerant inlet temperature T_in [°C]",  75.0)
    m_dot_kgh = get_input("Mass flow rate m_dot [kg/h]",               1.5)

    print("\n### Simulation Settings ###")
    N_cells = get_input("Cells per pass N_cells_per_pass",  200)

    print("\n" + "=" * 70)
    print("  RUNNING SIMULATION...")
    print("=" * 70)

    r = run_condenser(T_amb, P_cond, T_in, m_dot_kgh,
                      N_cells_per_pass=N_cells, verbose_cells=False)

    print(f"\n  Q_total   = {r['Q_total']:.2f} W")
    print(f"  Q_amb     = {r['Q_amb']:.2f} W  (heat rejected to ambient)")
    print(f"  Q_int     = {r['Q_int']:.2f} W  (total interior leak)")
    print(f"  Q_int_fz  = {r['Q_int_fz']:.2f} W  (leak into freezer)")
    print(f"  Q_int_ff  = {r['Q_int_ff']:.2f} W  (leak into fresh food)")
    print(f"  dP        = {r['dP_total_bar']:.4f} bar")

    tot = max(r['Q_tape']+r['Q_contact']+r['Q_cavity'], 1e-9)
    print(f"\n  Heat path breakdown:")
    print(f"    Tape     = {r['Q_tape']/tot*100:.1f}%")
    print(f"    Contact  = {r['Q_contact']/tot*100:.1f}%")
    print(f"    Cavity   = {r['Q_cavity']/tot*100:.1f}%")

    print(f"\n  Per-wall breakdown:")
    for wname, wd in r['per_wall'].items():
        print(f"    {wname:6s}  Q_amb={wd['Q_amb']:.2f} W  "
              f"Q_int_fz={wd['Q_int_fz']:.2f} W  "
              f"Q_int_ff={wd['Q_int_ff']:.2f} W")