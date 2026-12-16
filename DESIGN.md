# MirrorDroid — Design System ("Fluid Kinetic Pulse")

## 1. Visual Direction & Brand Motif
- **Identity Motif**: **Dynamic Dual-Wave Ribbon Emblem** — two fluid, interlocking S-curve streams in Electric Cyan (`#00D2FF`) and Live Signal Emerald (`#00F29B`) converging around a warm Coral-Amber focal core (`#FF7A45`) on a deep obsidian contour. Zero rectangular phone frames, zero white square backgrounds, and zero nested box borders.
- **Spatial Philosophy ("Tidak Kaku")**:
  - Replace rigid "box-inside-box-inside-box" `1px solid #30363D` frames with an **open obsidian canvas (`#070B12`)**, soft tonal elevation (`#0E1525` -> `#152036`), pill/capsule interactive contours (`14px`–`24px` radii), and asymmetric hero-to-detail rhythm.
  - Every view has **one primary focal point** (e.g., the live connection stream/action pod on Laptop, or the interactive touch canvas / connection capsule on Mobile).
- **Dials**: `ENERGY 2 / RHYTHM 3 / MOTION 2`

## 2. Color & Contrast Tokens (WCAG AA Verified)
| Token | Hex | Role | Contrast vs Canvas (`#070B12`) |
|---|---|---|---|
| `--bg-canvas` | `#070B12` | Primary deep obsidian backdrop | — |
| `--bg-surface` | `#0E1525` | Primary elevated contour surface | — |
| `--bg-elevated` | `#162036` | Interactive pill / control surface | — |
| `--text-primary` | `#F0F6FC` | Headings, active labels, primary values | **18.1 : 1** (AAA) |
| `--text-secondary` | `#94A3B8` | Supporting descriptions, metadata | **7.1 : 1** (AA) |
| `--accent-cyan` | `#00D2FF` | Primary brand stream & focus ring | **11.4 : 1** (AAA) |
| `--accent-emerald` | `#00F29B` | Live connection & active transmission | **13.6 : 1** (AAA) |
| `--accent-coral` | `#FF6B4A` | Focal core / stop & alert actions | **6.4 : 1** (AA) |

## 3. Typography & Hierarchy
- **Display / Brand Title**: `Plus Jakarta Sans` / `Segoe UI Semibold`, `20px–26px`, weight `700`, tight tracking (`-0.02em`).
- **Section Header**: `14px–15px`, weight `700`, clean typographic hierarchy without decorative emoji clutter.
- **Body / Control Copy**: `13px`, weight `500–600`, line-height `1.5`, max measure `60ch`.
- **Telemetry / Mono**: `JetBrains Mono` / `Cascadia Code` / `Consolas`, `11.5px`, `tabular-nums` for latency, FPS, and IP addresses.

## 4. Component Contour Rules
1. **Top Navigation & Mode Switcher**: Floating capsule switcher (`border-radius: 14px`) with active gradient pill (`#0284C7` -> `#00D2FF`) and live status indicator pill.
2. **Hero Presence & QR Showcase**: Asymmetric 2-column layout pairing the fluid control stream on the left with a floating soft-contoured QR pod (`border-radius: 22px`) on the right.
3. **Mobile Web & Android Client**: Inline animated SVG / Canvas dual-wave emblem, open hero header, contoured action cards (`22px` radius), floating pill HUD (`999px` capsule), and ergonomic bottom virtual keyboard dock.

