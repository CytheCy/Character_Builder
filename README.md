# Character Builder

A native Qt 6 desktop app for Fedora KDE. A quiet forest-green sidebar, portrait thumbnails, full-image viewing, and an autosaving Markdown notebook keep your characters together. Runs on Wayland and X11; no server or browser required.

## Run

Requires Python 3.11+ and PySide6. If PySide6 is already available:

```bash
./run.sh
```

Otherwise, create a virtual environment:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install .
./run.sh
```

Run `./install.sh` to add Character Builder to KDE's application menu. It installs dependencies in `.venv` if needed and creates a launcher for this checkout, so keep the folder in place. No root access required.

You can also open a particular project:

```bash
./run.sh /home/cport/MEGA/Character
```

## Projects and notes

Use **Settings → Browse… → Save settings** to select the project folder containing your character group folders, such as `/home/cport/MEGA/Character`. Under **Appearance**, choose **Light** or **Dark** and save to apply the theme. The app remembers the theme, project folder, selected group, and window size. On first launch it opens `/home/cport/MEGA/Character` when available. An existing saved selection of the former default `Character/Nursery` is upgraded to `Character`, keeping Nursery selected.

Each immediate subfolder becomes a named character group. Hover over **Group** at the top of the sidebar to open the drop-down and choose another group; click and keyboard navigation also work. The selected group's images become its character tree. Characters are sorted by name, with connected sets of linked characters kept together. Empty groups are supported. Hidden folders and a project-level `Notes` folder are excluded from the group list.

For example:

```text
Character/
  Nursery/
    Bonnie.jpeg
    Notes/
      Bonnie.md
  Retro/
    Alice.png
    Notes/
      Alice.md
```

The sidebar supports search and keyboard navigation. Supported formats come from Qt, including JPEG, PNG, WebP, BMP, and GIF (first frame). Only images directly inside the selected group are loaded; nested subfolders and vector/document formats are excluded. The character portrait appears at the top of the right panel. Portraits retain their aspect ratio and are never modified.

Inside the selected group, the app creates a `Notes` folder and an empty UTF-8 Markdown file for each character if missing: `Nursery/Bonnie.jpeg` pairs with `Nursery/Notes/Bonnie.md`. Existing files are preserved. Two image files with the same stem in one group must be renamed to give each character its own notes. Different groups can use the same character names with separate notes. Files removed from a group never cause note deletion.

Notes save immediately whenever their text changes, including undo and redo. Writes use Qt's atomic file replacement. If a save fails, the editor keeps your text and blocks navigation or closing until saved. The status message shows the failure, with details on hover; Ctrl+S retries saving. External note changes are detected before saving to avoid overwriting another editor's work. If there is a conflict, copy your draft to a separate file before reopening the app to read the external version. Atomic replacement still has a brief check/write race with other programs; avoid editing the same file concurrently. Group folders and the selected group’s contents refresh automatically; **Refresh project** rescans manually.

Notes use the same in-place Markdown formatting as MDPad, including its default 14 px gap after each paragraph (Enter). Headings, bold, italics, inline code, lists, quotes, and links are styled while editing; source markers reappear on the active line. Enter continues bullet and numbered lists, and Enter on an empty item ends the list. Fenced code appears in a panel with a copy button. Tables render as aligned cells; click a row to edit it, use Tab/Shift+Tab to move between cells, and Enter at the end of a data row to add a row. Formatting preserves the original Markdown on disk.

The top-right Lucide controls minimize, maximize/restore, and close the window. The right panel is visible by default alongside the character notes. Panel widths save automatically when you drag the dividers and are restored the next time you open the app. Drag the top bar to move the window, or double-click it to maximize/restore. Closing still checks that notes are saved.

The right panel's **Birth Year** text field belongs to the selected character and saves immediately. It is stored as a quoted `birth_year` value in YAML front matter at the start of that character's `.md` file. The notes editor shows the Markdown body separately from this metadata. Clearing the field removes the birth year; other front matter is preserved.

Under **Linked**, search the drop-down for another character in the selected group, choose the character, and click **Add link** (or press Enter). The list excludes the selected character and existing links. Links save immediately to both characters' front matter as a JSON array, which is also valid YAML: `linked: ["Alice", "Bob"]`. Linking Alice to Bob also links Bob to Alice. Select a linked character and click **Remove link** to remove both ends, or double-click a name to open that character. Notes and other metadata are preserved. Linked sets appear consecutively in the left tree, including chains of links, and remain grouped after reopening the project.

The character's name appears above the Notes editor, with their age beneath it as **XX Years Old**, calculated as Current Year minus Birth Year. It updates immediately when either year changes. The age is hidden when Birth Year is empty or is not a whole number.

**Open folder** opens the project in your file manager. Settings are stored through Qt in your user configuration directory.

Hover over the calendar icon beside **Open folder** to open the current-year selector. Scroll through the years and click one to select it; the list extends in either direction as you scroll. The selection starts at today's year and is remembered between sessions. Moving away dismisses the pop-up; clicking the icon or using the keyboard also opens it.

| Shortcut | Action |
| --- | --- |
| Ctrl+, | Project settings |
| Ctrl+F | Search characters |
| Ctrl+S | Retry saving notes |
| F5 | Refresh project |

## Verify

```bash
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
```

Tests use temporary projects and never write to your real character notes.
