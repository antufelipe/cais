# Tabs, groups and grid

![A 2×2 grid with four tabs, switching to 3 columns](img/abas-e-grupos.gif)

## What it is

A **group** puts several tabs in a **grid** of panels, one terminal per panel. Layouts: **1 panel**, **Side by side**, **3 columns**, **2×2 grid** and **2×3 grid**. In the tab strip the group becomes a chip (`Group 1 ×4`) that sums up the worst state among its tabs. A loose tab is a group of one.

## Why

Follow two to six conversations at once without switching tabs: for example, the front-end agent and the API agent side by side. With twenty tabs open, each closed group takes a single chip and the strip stays readable.

## How to use it

- **Create a group:** **Ctrl+\\** splits to the right and creates a side-by-side group. **Ctrl+Shift+\\** creates a 2×2 grid with the most urgent loose tabs. The same shortcut again ungroups. You can also drag a tab onto the middle of another tab or a chip.
- **Change the layout:** from the [command palette](command-palette.md) (**Ctrl+K** or **Go to…**, type "layout"), from the chip's **▾** menu (**Change layout ▸**) or from the layout button on the tab card.
- **Move focus:** click a panel, or use **Ctrl+1 … Ctrl+6** for panel N. The focused panel gets a frame and its card is highlighted.
- **Fill the grid:** drag a row from Departures or a tab onto an empty panel, or use **New conversation here ▾** in the panel.
- **Move between groups:** **Ctrl+Tab** / **Ctrl+Shift+Tab**. **Alt+1 … 9** (or **Ctrl+Alt+1 … 9**) goes to group N in the strip.
- **Group menu** (▾ on the chip or right-click): New conversation in this group, Rename (F2), Change layout, Open in new window, Ungroup and Close the group's tabs.

## Details and limits

- Each panel has a frame in the Project color. Color never means state: the state stays in the code, such as `WAIT`.
- A group is also a [tunnel](tunnel.md) channel: the tabs in a group can talk to each other.
- A group can move to its [own window](detached-window.md) and comes back with [restore](restore-session.md) when Cais reopens.
- Ungrouping closes nothing: the tabs stay open, each one loose.
