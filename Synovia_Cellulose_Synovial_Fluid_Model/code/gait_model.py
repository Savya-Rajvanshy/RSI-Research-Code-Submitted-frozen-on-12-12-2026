"""
Knee lubrication across one gait cycle.

At each moment of the step:
  load W(t), flexion angle -> sliding speed U(t)
  -> shear rate (U / h)  -> viscosity (Carreau-Yasuda)
  -> Hersey number (eta * U / W)
  -> minimum film thickness (soft Hamrock-Dowson, isoviscous-elastic regime)
  -> lambda ratio (h / surface roughness) -> lubrication regime -> friction estimate

Shear rate depends on film thickness and film thickness depends on viscosity,
so each time step is solved by fixed-point iteration.

EVERY NUMBER MARKED "PLACEHOLDER" MUST BE REPLACED before it goes in the paper:
  * load curve  -> OrthoLoad knee contact force data (orthoload.com)
  * fluid parameters -> published synovial fluid rheology + your own fitted gel data
"""

import numpy as np
import matplotlib.pyplot as plt
from scipy.optimize import curve_fit

# ---------------------------------------------------------------- constants
BODY_MASS = 70.0          # kg, PLACEHOLDER
G = 9.81
R_EQ = 0.10               # m, equivalent contact radius of the tibiofemoral joint, PLACEHOLDER
R_CONDYLE = 0.035         # m, femoral condyle radius used to turn rotation into sliding, PLACEHOLDER
SLIP_FRACTION = 0.3       # share of rolling motion that is actually sliding, PLACEHOLDER
E_CART = 10e6             # Pa, cartilage elastic modulus, PLACEHOLDER
NU_CART = 0.45            # Poisson ratio
ROUGHNESS = 0.3e-6        # m, composite Ra of both cartilage surfaces, PLACEHOLDER
K_ELLIP = 1.0             # ellipticity ratio (1 = circular contact)
MU_BOUNDARY = 0.10        # friction in boundary regime, PLACEHOLDER
MU_FLUID = 0.005          # friction in full-film regime, PLACEHOLDER

# Reduced modulus for two identical cartilage surfaces
E_PRIME = E_CART / (1 - NU_CART**2)

# ---------------------------------------------------------------- gait inputs
def gait_cycle(n=400, period=1.1):
    """Synthetic walking cycle. Swap for OrthoLoad data when you have it."""
    t = np.linspace(0, period, n)
    p = t / period  # 0..1 of the stride

    # Double-hump contact force: heel strike (~15%) and push-off (~45%), low in swing
    bw = BODY_MASS * G
    force = bw * (0.3
                  + 2.4 * np.exp(-((p - 0.15) / 0.06) ** 2)
                  + 2.0 * np.exp(-((p - 0.45) / 0.07) ** 2))
    force[p > 0.62] = 0.3 * bw  # swing phase, PLACEHOLDER shape

    # Knee flexion angle: small bump in stance, big peak (~60 deg) in swing
    flex = np.radians(5
                      + 15 * np.exp(-((p - 0.15) / 0.07) ** 2)
                      + 55 * np.exp(-((p - 0.72) / 0.10) ** 2))
    omega = np.gradient(flex, t)                       # rad/s
    speed = np.abs(omega) * R_CONDYLE * SLIP_FRACTION  # m/s
    speed = np.maximum(speed, 1e-4)                    # avoid divide by zero at reversals
    return t, p, force, speed

# ---------------------------------------------------------------- rheology
def carreau_yasuda(gamma_dot, eta0, eta_inf, lam, n, a=2.0):
    """eta = eta_inf + (eta0 - eta_inf) * [1 + (lam*gamma_dot)^a]^((n-1)/a)"""
    return eta_inf + (eta0 - eta_inf) * (1 + (lam * gamma_dot) ** a) ** ((n - 1) / a)

FLUIDS = {
    # name: (eta0 Pa.s, eta_inf Pa.s, lambda s, n)   ALL PLACEHOLDERS
    "Healthy synovial fluid": (20.0, 0.001, 2.0, 0.45),
    "Osteoarthritic fluid":   (2.0,  0.001, 0.5, 0.55),
    "Cellulose gel (yours)":  (5.0,  0.001, 1.0, 0.45),
}

def fit_carreau_yasuda(shear_rates, viscosities):
    """Fit your measured falling-ball data. Returns (eta0, eta_inf, lam, n)."""
    p0 = [max(viscosities), 0.001, 1.0, 0.5]
    bounds = ([0, 0, 1e-4, 0.05], [1e4, 1.0, 1e3, 1.0])
    params, _ = curve_fit(lambda g, *p: carreau_yasuda(g, *p),
                          shear_rates, viscosities, p0=p0, bounds=bounds)
    return tuple(params)

# ---------------------------------------------------------------- lubrication
def soft_ehl_film(eta, U, W):
    """
    Hamrock-Dowson minimum film thickness, isoviscous-elastic (soft) regime:
      H_min = 7.43 * (1 - 0.85 e^(-0.31k)) * U_bar^0.65 * W_bar^-0.21
    U_bar = eta*U/(E'R), W_bar = W/(E'R^2), h = H*R
    Assumes steady speed and a Newtonian fluid. Neither is true in a knee;
    we use the local shear-thinned viscosity at each step as an approximation.
    """
    U_bar = eta * U / (E_PRIME * R_EQ)
    W_bar = W / (E_PRIME * R_EQ ** 2)
    H = 7.43 * (1 - 0.85 * np.exp(-0.31 * K_ELLIP)) * U_bar ** 0.65 * W_bar ** -0.21
    return H * R_EQ

def solve_step(U, W, rheo, iters=50):
    """Fixed-point loop: guess h -> shear rate -> viscosity -> new h."""
    h = 1e-6
    for _ in range(iters):
        gamma_dot = U / h
        eta = carreau_yasuda(gamma_dot, *rheo)
        h_new = soft_ehl_film(eta, U, W)
        if abs(h_new - h) / h < 1e-6:
            break
        h = 0.5 * h + 0.5 * h_new  # damped update for stability
    return h, gamma_dot, eta

def friction_from_lambda(lam):
    """Illustrative blend: boundary friction when lambda<1, fluid friction when lambda>3."""
    frac_fluid = np.clip((lam - 1) / 2, 0, 1)
    return MU_BOUNDARY * (1 - frac_fluid) + MU_FLUID * frac_fluid

def run(rheo):
    t, p, W, U = gait_cycle()
    out = {k: np.zeros_like(t) for k in ("h", "shear", "eta", "hersey", "lam", "mu")}
    for i in range(len(t)):
        h, gd, eta = solve_step(U[i], W[i], rheo)
        out["h"][i], out["shear"][i], out["eta"][i] = h, gd, eta
        out["hersey"][i] = eta * U[i] / W[i]
        out["lam"][i] = h / ROUGHNESS
        out["mu"][i] = friction_from_lambda(out["lam"][i])
    return p, W, U, out

# ---------------------------------------------------------------- main
if __name__ == "__main__":
    fig, ax = plt.subplots(4, 1, figsize=(8, 11), sharex=True)
    p, W, U, _ = run(next(iter(FLUIDS.values())))
    ax[0].plot(p * 100, W / (BODY_MASS * G), color="black")
    ax[0].set_ylabel("Contact force (x BW)")
    ax0b = ax[0].twinx()
    ax0b.plot(p * 100, U * 1000, color="grey", ls="--")
    ax0b.set_ylabel("Sliding speed (mm/s)", color="grey")

    for name, rheo in FLUIDS.items():
        p, W, U, o = run(rheo)
        ax[1].semilogy(p * 100, o["eta"], label=name)
        ax[2].semilogy(p * 100, o["h"] * 1e9, label=name)
        ax[3].plot(p * 100, o["mu"], label=name)
        print(f"{name:26s} mean mu = {o['mu'].mean():.4f}   "
              f"min film = {o['h'].min()*1e9:7.1f} nm   "
              f"time in boundary (lambda<1) = {(o['lam'] < 1).mean()*100:4.0f}%")

    ax[1].set_ylabel("Viscosity (Pa.s)")
    ax[2].axhline(ROUGHNESS * 1e9, color="red", ls=":", label="Roughness (lambda = 1)")
    ax[2].set_ylabel("Film thickness (nm)")
    ax[3].set_ylabel("Friction coefficient")
    ax[3].set_xlabel("Gait cycle (%)")
    for a in ax[1:]:
        a.legend(fontsize=8)
    for a in ax:
        a.axvspan(62, 100, color="0.93", zorder=0)  # swing phase
    fig.suptitle("Knee lubrication across one gait cycle (placeholder inputs)")
    fig.tight_layout()
    fig.savefig("gait_friction.png", dpi=150)

    # Example: fitting your own viscometer data
    demo_shear = np.array([0.1, 0.5, 1, 5, 10, 50])
    demo_eta = carreau_yasuda(demo_shear, 5, 0.001, 2, 0.4) * (1 + 0.05 * np.random.randn(6))
    print("Fitted (eta0, eta_inf, lambda, n):", np.round(fit_carreau_yasuda(demo_shear, demo_eta), 4))
