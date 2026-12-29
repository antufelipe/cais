# Tabs, groups and windows

A **group** shows two to six tabs side by side. Use it to follow, for example, the front-end agent and the API agent at the same time.

![A 2×2 grid with four tabs, switching to 3 columns](img/abas-e-grupos.gif)

## Create a group

- **Ctrl+\\** splits the screen and creates a group with two panels.
- **Ctrl+Shift+\\** creates a 2×2 grid with your most urgent loose tabs.
- Or drag a tab onto the middle of another tab.

The same shortcut ungroups. Ungrouping closes nothing.

## Work in a group

| To | Do this |
|---|---|
| Change the layout | the group's **▾** menu › **Change layout**. Options: 1 panel, side by side, 3 columns, 2×2 and 2×3 |
| Fill an empty panel | drag a tab onto it, or use **New conversation here ▾** |
| Focus a panel | click it, or press **Ctrl+1** to **Ctrl+6** |
| Go to another group | **Ctrl+Tab**, or **Alt+1** to **Alt+9** |
| Rename the group | **F2** |

In the tab strip, a group is a single chip that shows the most urgent state among its tabs. The tabs of a group can also talk to each other through the [tunnel](tunnel.md).

## Use a second monitor

**Ctrl+Shift+D** moves the group to its own window. The terminals keep running, without restarting. Press it again in that window, or click **Bring back** in the main one, to return.

![Detaching the Checkout group into its own window and bringing it back](img/janela-destacada.gif)

- The detached window counts and flashes only for its own tabs.
- When Cais reopens, the group opens detached again.
- [Tower](tower.md) is only available in the main window.

## Good to know

The frame around a panel uses the Project's color. It never means a state: for that, read the code on the tab, such as [`WAIT`](tab-states.md).
