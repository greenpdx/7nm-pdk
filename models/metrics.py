"""Device metrics from an Id(Vds, Vgs) grid: the same code for NEGF and for the models."""
import numpy as np

I_TH = 1e-7          # A/um, constant-current threshold


def metrics(vgs, vds, id_grid, w_eff_um, vdd):
    """Ion, Ioff (A/um), SS (mV/dec, at VDD), DIBL (mV/V), Vth lin and sat (V)."""
    i = np.abs(id_grid) / w_eff_um
    sat = int(np.argmin(np.abs(vds - vdd)))
    lin = int(np.argmin(np.abs(vds - 0.05)))
    ion, ioff = i[sat, -1], i[sat, 0]

    def vth(row):
        logi = np.log10(np.maximum(row, 1e-30))
        if row[0] > I_TH or row[-1] < I_TH:
            return np.nan
        return float(np.interp(np.log10(I_TH), logi, vgs))

    v_lin, v_sat = vth(i[lin]), vth(i[sat])
    row = i[sat]
    logi = np.log10(np.maximum(row, 1e-30))
    below = row < I_TH
    slopes = np.diff(vgs) / np.maximum(np.diff(logi), 1e-12) * 1e3
    use = below[1:] & below[:-1]
    ss = float(np.min(slopes[use])) if use.any() else float(slopes[0])
    return {
        "ion": float(ion), "ioff": float(ioff), "ion_ioff": float(ion / max(ioff, 1e-30)),
        "ss": ss, "dibl": float((v_lin - v_sat) / (vdd - 0.05) * 1e3),
        "vth_lin": v_lin, "vth_sat": v_sat,
    }
