import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
from matplotlib.collections import LineCollection
import numpy as np
import io
import base64

# The same neutral dark look as the page. Colour is kept for bodies and data
BACKGROUND = '#07090d'
TEXT = '#eceef1'
TEXT_DIM = '#aeb5c0'
SUN = '#ffd98a'
SPACECRAFT = '#8cc8d8'
BODY_COLORS = {
    'Mercury': '#b3aba2', 'Venus': '#e3c58f', 'Earth': '#6fa8dc', 'Mars': '#de7650', 'Jupiter': '#d3a06e',
    'Saturn': '#e6ce97', 'Uranus': '#9ad6db', 'Neptune': '#6c8be8', 'Pluto': '#c9a98a',
}
# One hue from dark (slow) to light (fast), readable for colour-blind readers
SPEED = mcolors.LinearSegmentedColormap.from_list('speed', ['#2a5488', '#5b95d6', '#d9ebff'])

STYLE = {
    'figure.facecolor': BACKGROUND, 'axes.facecolor': BACKGROUND, 'axes.edgecolor': '#3a404b',
    'axes.labelcolor': TEXT_DIM, 'text.color': TEXT, 'xtick.color': '#3a404b', 'ytick.color': '#3a404b',
    'xtick.labelcolor': TEXT_DIM, 'ytick.labelcolor': TEXT_DIM, 'grid.color': '#1a1e25', 'grid.linewidth': 0.8,
    'axes.grid': True, 'axes.axisbelow': True, 'axes.spines.top': False, 'axes.spines.right': False,
    'axes.titlecolor': TEXT, 'axes.titlesize': 14, 'axes.titleweight': 'bold', 'axes.titlelocation': 'left',
    'font.family': 'sans-serif', 'font.sans-serif': ['IBM Plex Sans', 'DejaVu Sans'], 'font.size': 12,
    'legend.frameon': False, 'legend.labelcolor': TEXT_DIM,
}
plt.rcParams.update(STYLE)


def body_color(body, fallback='#aaaaaa'):
    return BODY_COLORS.get(body.title(), fallback)


def fig_to_base64(fig):
    """Convert matplotlib figure to base64 string for sending to browser"""
    buf = io.BytesIO()
    fig.savefig(buf, format='png', dpi=150,
                bbox_inches='tight', pad_inches=0.25,
                facecolor=fig.get_facecolor())
    buf.seek(0)
    b64 = base64.b64encode(buf.read()).decode('utf-8')
    plt.close(fig)
    return b64


def draw_dot(ax, x, y, color, size=90, label=None):
    """A body, with a ring in the background colour so that it stands off the lines under it"""
    ax.scatter([x], [y], s=size, c=color, zorder=10, edgecolors=BACKGROUND, linewidth=1.5, label=label)


def square_view(ax, reach):
    """Equal scales, centred on the Sun, with room around the outermost orbit"""
    ax.set_aspect('equal')
    ax.set_xlim(-reach * 1.15, reach * 1.15)
    ax.set_ylim(-reach * 1.15, reach * 1.15)
    ax.set_xlabel('X (AU)')
    ax.set_ylabel('Y (AU)')


def plot_orbit(orbit_data, title=None):
    """
    Orbital trajectory plot
    Left: XY orbit path colored by speed
    Right: distance and speed over time, each on its own axis
    """
    x = np.array(orbit_data['x'])
    y = np.array(orbit_data['y'])
    r = np.array(orbit_data['r'])
    v = np.array(orbit_data['v'])
    t = np.array(orbit_data['t'])
    body = orbit_data['body'].title()
    color = body_color(body, orbit_data.get('color', '#5b95d6'))
    elems = orbit_data.get('elements', {})

    fig = plt.figure(figsize=(14, 7), layout='constrained')
    grid = fig.add_gridspec(2, 2, width_ratios=[1.15, 1])
    ax = fig.add_subplot(grid[:, 0])
    ax_r = fig.add_subplot(grid[0, 1])
    ax_v = fig.add_subplot(grid[1, 1], sharex=ax_r)
    fig.suptitle(title or f"{body} orbital trajectory", x=0.012, ha='left', fontsize=18, fontweight='bold')

    # ── LEFT: Orbital path ──────────────────────────────────
    points = np.column_stack([x, y])
    path = LineCollection(np.stack([points[:-1], points[1:]], axis=1), cmap=SPEED,
                          norm=mcolors.Normalize(vmin=v.min(), vmax=v.max()), linewidth=2.4, capstyle='round')
    path.set_array(v[:-1])
    ax.add_collection(path)
    draw_dot(ax, 0, 0, SUN, 260, 'Sun')
    draw_dot(ax, x[0], y[0], color, 130, f'{body} at the start')

    # Perihelion and aphelion exist on the plot only if a full orbit is drawn;
    # the ends of a partial arc are not apsides.
    period = elems.get('period_days')
    full_orbit = period is None or t[-1] >= 0.999 * period
    if full_orbit:
        for name, i in (('Perihelion', np.argmin(r)), ('Aphelion', np.argmax(r))):
            ax.plot([0, x[i]], [0, y[i]], color='#4a515d', linewidth=1, linestyle=(0, (4, 4)), zorder=1)
            ax.scatter([x[i]], [y[i]], s=34, c=TEXT, zorder=9)
            # The label goes inside the orbit, towards the Sun
            ax.annotate(name, (x[i], y[i]), xytext=(-12 if x[i] > 0 else 12, 10), textcoords='offset points',
                        ha='right' if x[i] > 0 else 'left', fontsize=12, color=TEXT)

    bar = fig.colorbar(path, ax=ax, orientation='horizontal', shrink=0.55, pad=0.02, aspect=36)
    bar.set_label('Orbital speed (AU/day)')
    bar.outline.set_visible(False)
    ax.set_title('Orbital path')
    square_view(ax, max(np.abs(x).max(), np.abs(y).max()))
    ax.legend(loc='best', fontsize=11)

    # ── RIGHT: Distance and speed over time ─────────────────
    for panel, values, name, line in ((ax_r, r, 'Distance from the Sun (AU)', color),
                                      (ax_v, v, 'Orbital speed (AU/day)', '#5b95d6')):
        panel.plot(t, values, color=line, linewidth=2)
        panel.set_title(name)
        panel.margins(x=0.01, y=0.12)
    ax_r.tick_params(labelbottom=False)
    ax_v.set_xlabel('Time (days)')

    rows = (('Semi-major axis', 'semi_major_axis_au', ' AU'), ('Eccentricity', 'eccentricity', ''), ('Period', 'period_days', ' days'),
            ('Perihelion', 'perihelion_au', ' AU'), ('Aphelion', 'aphelion_au', ' AU'))
    fig.supxlabel('     '.join(f"{name} {elems.get(key, '?')}{unit}" for name, key, unit in rows),
                  x=0.012, ha='left', fontsize=13, color=TEXT_DIM)
    return fig_to_base64(fig)


def plot_hohmann(transfer_data):
    """Plot Hohmann transfer orbit between two planets"""
    fig, ax = plt.subplots(figsize=(9, 9), layout='constrained')

    r1 = transfer_data['r1_au']
    r2 = transfer_data['r2_au']
    body1 = transfer_data['from'].title()
    body2 = transfer_data['to'].title()
    tx = transfer_data['transfer_x']
    ty = transfer_data['transfer_y']

    # Circular orbits of the two planets
    theta = np.linspace(0, 2*np.pi, 300)
    for radius, body in ((r1, body1), (r2, body2)):
        ax.plot(radius*np.cos(theta), radius*np.sin(theta), color=body_color(body), linewidth=1.2,
                alpha=0.6, label=f'{body} orbit')
    ax.plot(tx, ty, color=SPACECRAFT, linewidth=2.6, label='Transfer orbit')
    draw_dot(ax, 0, 0, SUN, 260)
    ax.annotate('Sun', (0, 0), xytext=(14, -4), textcoords='offset points', fontsize=12)

    for i, body, event, dy in ((0, body1, 'departure', 10), (-1, body2, 'arrival', -18)):
        draw_dot(ax, tx[i], ty[i], body_color(body), 130)
        ax.annotate(f'{body}, {event}', (tx[i], ty[i]), xytext=(-12 if tx[i] > 0 else 12, dy),
                    textcoords='offset points', ha='right' if tx[i] > 0 else 'left', fontsize=12)

    info = (f"Duration {transfer_data['transfer_days']} days, heliocentric leg only\n"
            f"Δv₁ {transfer_data['delta_v1_km_s']} km/s ({transfer_data['delta_v1']} AU/yr)\n"
            f"Δv₂ {transfer_data['delta_v2_km_s']} km/s ({transfer_data['delta_v2']} AU/yr)\n"
            f"Total Δv {transfer_data['total_delta_v_km_s']} km/s")
    fig.supxlabel(info, x=0.02, ha='left', fontsize=13, color=TEXT_DIM, linespacing=1.5)

    ax.set_title(f'Hohmann transfer from {body1} to {body2}', fontsize=15, pad=12)
    ax.legend(fontsize=11, loc='upper right')
    square_view(ax, max(r1, r2))
    return fig_to_base64(fig)


def plot_multi_orbit(orbits_data, title="Solar System Orbits"):
    """Plot multiple planet orbits on same figure"""
    fig, ax = plt.subplots(figsize=(10, 10), layout='constrained')
    reach = 0
    for orbit in orbits_data:
        x = np.array(orbit['x'])
        y = np.array(orbit['y'])
        body = orbit['body'].title()
        color = body_color(body, orbit.get('color', '#aaaaaa'))
        a = orbit['elements']['semi_major_axis_au']
        ax.plot(x, y, color=color, linewidth=1.6)
        draw_dot(ax, x[0], y[0], color, 80, f"{body}, a = {a} AU")
        reach = max(reach, np.abs(x).max(), np.abs(y).max())
    draw_dot(ax, 0, 0, SUN, 260, 'Sun')
    ax.set_title(title, fontsize=15, pad=12)
    square_view(ax, reach)
    ax.legend(fontsize=11, loc='upper right')
    return fig_to_base64(fig)

# ── TEST ──────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    sys.path.append('.')
    from physics_engine import compute_orbit, compute_hohmann

    print("Testing orbit plot...")
    orbit = compute_orbit("mars", duration_days=687)
    b64 = plot_orbit(orbit, "Mars — One Full Orbit")
    with open("test_mars_orbit.png", "wb") as f:
        f.write(base64.b64decode(b64))
    print("Saved test_mars_orbit.png")

    print("Testing Hohmann transfer plot...")
    transfer = compute_hohmann("earth", "mars")
    b64 = plot_hohmann(transfer)
    with open("test_hohmann.png", "wb") as f:
        f.write(base64.b64decode(b64))
    print("Saved test_hohmann.png")

    print("Testing multi-orbit plot...")
    from physics_engine import compute_multi_orbit
    orbits = compute_multi_orbit(
        ["mercury","venus","earth","mars"],
        duration_days=687
    )
    b64 = plot_multi_orbit(orbits, "Inner Solar System")
    with open("test_multi_orbit.png", "wb") as f:
        f.write(base64.b64decode(b64))
    print("Saved test_multi_orbit.png")

    print("\nAll plots generated successfully!")
    print("Check test_mars_orbit.png, test_hohmann.png, test_multi_orbit.png")