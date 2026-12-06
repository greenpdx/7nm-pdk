"""A small 2D Laplace solver for capacitance per unit length.

Finite differences on a square grid. Every node has a permittivity; conductors are
node masks held at fixed potentials; outer edges are Neumann (no flux) unless the
x direction is periodic. The charge on a conductor is Gauss's law over the links
from its nodes to free nodes.
"""
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

EPS0 = 8.8541878128e-12   # F/m


def capacitance(eps, conductors, periodic_x=False):
    """Capacitance matrix (F/m) of the conductors.

    eps: (nx, nz) relative permittivity per node.
    conductors: list of (nx, nz) bool masks.
    """
    nx, nz = eps.shape
    n = nx * nz
    idx = np.arange(n).reshape(nx, nz)
    fixed = np.zeros((nx, nz), int) - 1
    for c, mask in enumerate(conductors):
        fixed[mask] = c

    links = []
    a, b = idx[:-1, :].ravel(), idx[1:, :].ravel()
    links.append((a, b))
    if periodic_x:
        links.append((idx[-1, :].ravel(), idx[0, :].ravel()))
    links.append((idx[:, :-1].ravel(), idx[:, 1:].ravel()))
    a = np.concatenate([l[0] for l in links])
    b = np.concatenate([l[1] for l in links])
    e = eps.ravel()
    g = 2 * e[a] * e[b] / (e[a] + e[b])            # harmonic mean; square cells so area/length = 1

    lap = sp.coo_matrix((np.r_[g, g, -g, -g], (np.r_[a, b, a, b], np.r_[b, a, a, b])), shape=(n, n)).tocsr()
    fx = fixed.ravel()
    free = fx < 0
    lu = spla.splu(lap[free][:, free].tocsc())
    out = np.zeros((len(conductors), len(conductors)))
    for c in range(len(conductors)):
        v = (fx == c).astype(float)
        rhs = -lap[free][:, ~free] @ v[~free]
        phi = v.copy()
        phi[free] = lu.solve(rhs)
        # charge on each conductor: flux out through its links to free nodes
        flux = g * (phi[a] - phi[b])
        for d in range(len(conductors)):
            q = flux[(fx[a] == d) & free[b]].sum() - flux[(fx[b] == d) & free[a]].sum()
            out[d, c] = EPS0 * q
    return out
