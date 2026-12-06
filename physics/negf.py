"""Ballistic mode-space NEGF, self-consistent with 2D Poisson, for one nanosheet.

The simulated plane is x (source to drain) by z (across the sheet). The gates sit
on top and bottom of the sheet (double gate; the narrow sheet sides are left out).
Across the sheet, the effective-mass Schroedinger equation is solved at every x
with hard walls at the oxide, giving subbands E_j(x) and wavefunctions psi_j(x, z).
Each subband is a 1D tight-binding chain along x, solved by NEGF with open
contacts, so source-to-drain tunneling is included. The sheet width is a box with
hard walls; its modes add a constant energy and are summed analytically into the
occupation, which is exact for ballistic transport with no x-dependence across y.

Both device types use the same equations for majority carriers. For PMOS the
potential and the voltages are mirrored (holes in place of electrons); the band gap
only shifts the gate work function, which is tuned to Ioff anyway.

Units: nm, eV, V, nm^-3 for densities, amperes and coulombs for outputs.
"""
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy.linalg import eigh_tridiagonal

HB2M = 0.0380998          # hbar^2 / (2 m0), eV nm^2
Q_EPS0 = 18.0951          # q / eps0, V nm
EPS0 = 8.8541878128e-21   # F / nm
Q = 1.602176634e-19       # C
KB = 8.617333262e-5       # eV / K
Q2_H = 3.874045846e-5     # q^2 / h, A / V


def fermi(x):
    """1 / (1 + exp(x)), without overflow."""
    return 0.5 * (1.0 - np.tanh(0.5 * x))


class Sheet:
    def __init__(self, node, carrier, temperature_c):
        dev, grid = node["device"], node["grid"]
        self.kt = KB * (temperature_c + 273.15)
        self.dx, self.dz, self.de = grid["dx"], grid["dz"], grid["de"]
        self.e_above = grid["e_above"]
        self.width = node["sheet_width"]
        self.thick = node["sheet_thickness"]
        lg, lu, lsd = node["gate_length"], node["underlap"], dev["source_drain_length"]

        # x: source | underlap | gate | underlap | drain
        self.length = 2 * lsd + 2 * lu + lg
        self.nx = int(round(self.length / self.dx)) + 1
        self.x = np.arange(self.nx) * self.dx
        self.gate = (self.x >= lsd + lu - 1e-9) & (self.x <= lsd + lu + lg + 1e-9)
        self.doped = (self.x <= lsd + 1e-9) | (self.x >= lsd + 2 * lu + lg - 1e-9)
        self.x_gate = (lsd + lu, lsd + lu + lg)

        # z: oxide | silicon | oxide, nodes on cell boundaries
        n_ox = int(round(node["eot"] / self.dz))
        n_si = int(round(self.thick / self.dz))
        assert abs(n_ox * self.dz - node["eot"]) < 1e-9 and abs(n_si * self.dz - self.thick) < 1e-9
        self.nz = 2 * n_ox + n_si + 1
        self.k_si = (n_ox, n_ox + n_si)                    # interface nodes
        self.inner = np.arange(n_ox + 1, n_ox + n_si)      # silicon nodes where carriers live
        cell_eps = np.full(self.nz - 1, dev["eps_ox"])
        cell_eps[n_ox:n_ox + n_si] = dev["eps_si"]
        self.cell_eps = cell_eps
        self.eps_ox = dev["eps_ox"]

        # silicon share of each node's control volume, for the doping
        si = np.zeros(self.nz)
        si[self.inner] = 1.0
        si[list(self.k_si)] = 0.5
        doping = dev["source_drain_doping"] * 1e-21          # cm-3 -> nm-3
        self.nd = np.outer(np.where(self.doped, doping, dev["channel_doping"] * 1e-21), si)

        self.valleys = carrier
        self.subbands = node["carriers"]["subbands"]
        self._poisson_matrix()

    # ---------- Poisson ----------
    def _poisson_matrix(self):
        nx, nz, dx, dz = self.nx, self.nz, self.dx, self.dz
        wx = np.full(nx, dx)
        wx[0] = wx[-1] = dx / 2
        hz = np.zeros(nz)
        hz[:-1] += dz / 2
        hz[1:] += dz / 2
        eps_row = np.zeros(nz)                     # eps for x-fluxes along each row of nodes
        eps_row[:-1] += self.cell_eps * dz / 2
        eps_row[1:] += self.cell_eps * dz / 2
        eps_row /= hz
        self.volume = np.outer(wx, hz)

        idx = np.arange(nx * nz).reshape(nx, nz)
        rows, cols, vals = [], [], []

        def couple(a, b, g):
            rows.extend([a, a, b, b])
            cols.extend([a, b, b, a])
            vals.extend([-g, g, -g, g])

        for k in range(nz):                         # x neighbours
            g = eps_row[k] * hz[k] / dx
            a, b = idx[:-1, k].ravel(), idx[1:, k].ravel()
            for i, j in zip(a, b):
                couple(i, j, g)
        for k in range(nz - 1):                     # z neighbours
            for i in range(nx):
                couple(idx[i, k], idx[i, k + 1], self.cell_eps[k] * wx[i] / dz)
        lap = sp.csr_matrix((vals, (rows, cols)), shape=(nx * nz, nx * nz))

        fixed = np.zeros((nx, nz), bool)            # gate electrodes, top and bottom
        fixed[self.gate, 0] = True
        fixed[self.gate, -1] = True
        self.fixed = fixed.ravel()
        keep = sp.diags((~self.fixed).astype(float))
        self.lap = (keep @ lap).tocsr()             # Dirichlet rows replaced below
        self.idx = idx

    def poisson(self, phi, n_ref, phi_ref, v_gate):
        """Nonlinear Poisson with n = n_ref exp((phi - phi_ref) / kT) (Newton)."""
        c = Q_EPS0 * self.volume.ravel()
        nd = self.nd.ravel()
        phi = phi.ravel().copy()
        n_ref, phi_ref = n_ref.ravel(), phi_ref.ravel()
        phi[self.fixed] = v_gate
        free = ~self.fixed
        for _ in range(50):
            n = n_ref * np.exp(np.clip((phi - phi_ref) / self.kt, -60, 40))
            f = self.lap @ phi + c * (nd - n)
            f[self.fixed] = 0.0
            jac = self.lap - sp.diags(np.where(free, c * n / self.kt, 0.0))
            jac = jac + sp.diags(self.fixed.astype(float))
            step = spla.spsolve(jac.tocsc(), -f)
            step = np.clip(step, -0.1, 0.1)
            phi += step
            if np.max(np.abs(step)) < 1e-7:
                break
        return phi.reshape(self.nx, self.nz)

    # ---------- across the sheet ----------
    def subbands_x(self, phi):
        """E[v, j, x] and psi[v, j, x, z_inner] for band edge -phi."""
        ec = -phi[:, self.inner]
        nv, ns = len(self.valleys), self.subbands
        e = np.zeros((nv, ns, self.nx))
        psi = np.zeros((nv, ns, self.nx, len(self.inner)))
        for v, val in enumerate(self.valleys):
            t = HB2M / (val["m_confined"] * self.dz ** 2)
            off = np.full(len(self.inner) - 1, -t)
            for i in range(self.nx):
                w, vec = eigh_tridiagonal(ec[i] + 2 * t, off, select="i", select_range=(0, ns - 1))
                e[v, :, i] = w
                psi[v, :, i, :] = vec.T / np.sqrt(self.dz)
        return e, psi

    # ---------- along the sheet ----------
    def width_occupation(self, energy, mu, m_width):
        """Sum over width modes of f(E + E_y - mu)."""
        ey = HB2M * (np.pi / self.width) ** 2 / m_width * np.arange(1, 200) ** 2
        ey = ey[ey < 1.5]
        return fermi((energy[..., None] + ey - mu) / self.kt).sum(-1)

    def transport(self, e_sub, mu_s, mu_d):
        """Electron density per nm per subband, and the current."""
        nv, ns, nx = e_sub.shape
        lo = min(e_sub[:, :, 0].min(), e_sub[:, :, -1].min())
        hi = max(mu_s, mu_d) + self.e_above * self.kt
        energy = np.arange(lo + self.de / 2, hi, self.de)
        dens = np.zeros((nv, ns, nx))
        current = 0.0
        for v, val in enumerate(self.valleys):
            t = HB2M / (val["m_transport"] * self.dx ** 2)
            u = e_sub[v]                                   # (ns, nx)
            a = energy[None, None, :] - (u[:, :, None] + 2 * t)   # (ns, nx, ne)

            def self_energy(u_end):
                c = 1 - (energy[None, :] - u_end[:, None]) / (2 * t)
                ka = np.arccos(c.astype(complex))
                ka = np.where(ka.imag < 0, -ka, ka)
                return -t * np.exp(1j * ka)
            s1, s2 = self_energy(u[:, 0]), self_energy(u[:, -1])
            g1, g2 = -2 * s1.imag, -2 * s2.imag
            a = a.astype(complex)
            a[:, 0, :] -= s1
            a[:, -1, :] -= s2

            # right- and left-connected Green's functions
            gr = np.empty_like(a)
            gl = np.empty_like(a)
            gr[:, -1] = 1 / a[:, -1]
            for i in range(nx - 2, -1, -1):
                gr[:, i] = 1 / (a[:, i] - t * t * gr[:, i + 1])
            gl[:, 0] = 1 / a[:, 0]
            for i in range(1, nx):
                gl[:, i] = 1 / (a[:, i] - t * t * gl[:, i - 1])
            # columns of G: from the source end and from the drain end
            col_s = np.empty_like(a)
            col_d = np.empty_like(a)
            col_s[:, 0] = gr[:, 0]                          # G_00 = 1/(a0 - t^2 gR_1) = gR_0
            for i in range(1, nx):
                col_s[:, i] = -t * gr[:, i] * col_s[:, i - 1]
            col_d[:, -1] = gl[:, -1]
            for i in range(nx - 2, -1, -1):
                col_d[:, i] = -t * gl[:, i] * col_d[:, i + 1]

            f_s = self.width_occupation(energy, mu_s, val["m_width"])
            f_d = self.width_occupation(energy, mu_d, val["m_width"])
            a_s = np.abs(col_s) ** 2 * g1[:, None, :]
            a_d = np.abs(col_d) ** 2 * g2[:, None, :]
            dens[v] = val["degeneracy"] * (a_s * f_s + a_d * f_d).sum(-1) * self.de / (2 * np.pi) / self.dx
            trans = g1 * g2 * np.abs(col_s[:, -1]) ** 2
            # degeneracy counts spin too, so each mode carries q^2/h
            current += val["degeneracy"] * Q2_H * (trans * (f_s - f_d)).sum() * self.de
        return dens, current

    def density3d(self, dens, psi):
        n = np.zeros((self.nx, self.nz))
        n[:, self.inner] = np.einsum("vjx,vjxz->xz", dens, psi ** 2) / self.width
        return n

    def gate_charge(self, phi, v_gate):
        """Charge on the gate electrodes (C, per sheet)."""
        top = (v_gate - phi[self.gate, 1]) / self.dz
        bot = (v_gate - phi[self.gate, -2]) / self.dz
        w = np.full(self.gate.sum(), self.dx)
        w[0] = w[-1] = self.dx / 2
        return EPS0 * self.eps_ox * ((top + bot) * w).sum() * self.width

    # ---------- one bias point ----------
    def solve(self, vg, vd, gate_offset, phi=None, tol=2e-4, max_iter=200):
        """Self-consistent point. vg, vd >= 0 for either device type (mirrored for PMOS).

        gate_offset is the gate's electrostatic potential at vg = 0; it stands for
        the work function. Returns a dict, and phi to seed the next point.
        """
        v_gate = vg + gate_offset
        mu_s, mu_d = 0.0, -vd
        if phi is None:
            phi = np.zeros((self.nx, self.nz))
            phi[self.gate, 0] = phi[self.gate, -1] = v_gate
        history = []
        for it in range(max_iter):
            e_sub, psi = self.subbands_x(phi)
            dens, current = self.transport(e_sub, mu_s, mu_d)
            n = self.density3d(dens, psi)
            new = self.poisson(phi, n, phi, v_gate)
            change = np.max(np.abs(new - phi))
            history.append(change)
            mix = 1.0 if change < 0.05 else 0.5
            phi = phi + mix * (new - phi)
            if change < tol:
                break
        e_sub, psi = self.subbands_x(phi)
        dens, current = self.transport(e_sub, mu_s, mu_d)
        return {
            "current": current,                                 # A per sheet
            "gate_charge": self.gate_charge(phi, v_gate),       # C per sheet
            "line_density": dens.sum((0, 1)),                   # carriers per nm along x
            "iterations": it + 1,
            "converged": history[-1] < tol,
            "band": e_sub.min(axis=(0, 1)),                     # lowest subband along x
        }, phi
