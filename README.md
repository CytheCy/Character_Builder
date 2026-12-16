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

The sidebar supports search and keyboard navigation. Supported formats come from Qt, including JPEG, PNG, WebP, BMP, and GIF (first frame). Only images directly inside the selected group are loaded; nested subfolders and vector/document formats are excluded. The character portrait appears at the top of the right panel and fills the available width while keeping its aspect ratio. Scroll down within the right panel to reach the lower text fields. Portrait files are never modified.

Click **+** in the left panel footer, enter a character name, and click **Create** to copy `/home/cport/MEGA/Character/Nursery/Blenda_NoGM.jpg` into the selected group as `Character name.jpg`. The new character is selected automatically. The source image and existing group files are preserved; a name already used by a character cannot be created again.

Each group receives an `Alt Pictures` folder when the project opens or refreshes. Hover over the upper right corner of a portrait and click **+** to choose an alternate image. The app copies it into that group's `Alt Pictures` folder with a numbered character name, such as `Mary01.jpg` or `Mary02.png`, preserving the source file and avoiding existing names. The newly added image appears immediately. When alternates exist, hover over the portrait and click the lower right chevron to cycle through them and back to the original. Alternate pictures stay out of the character list and share the character's notes.

When a project opens or refreshes, each group receives a `Character Template.md` copied from `/home/cport/MEGA/Character/Nursery/Character Template.md` if it has none. Edit a group's template to customize future notes for that group; existing templates are never replaced. The source file must be available when creating a missing template.

Inside the selected group, the app creates a `Notes` folder and a UTF-8 Markdown file for each character if missing: `Nursery/Bonnie.jpeg` pairs with `Nursery/Notes/Bonnie.md`. New notes copy the current contents of that group's `Character Template.md`, including when new images are detected automatically. Existing notes, including empty files, are preserved. Template edits affect only future notes. Two image files with the same stem in one group must be renamed to give each character its own notes. Different groups can use the same character names with separate notes. Files removed from a group never cause note deletion.

Notes save immediately whenever their text changes, including undo and redo. Writes use Qt's atomic file replacement. If a save fails, the editor keeps your text and blocks navigation or closing until saved. The status message shows the failure, with details on hover; Ctrl+S retries saving. External note changes are detected before saving to avoid overwriting another editor's work. If there is a conflict, copy your draft to a separate file before reopening the app to read the external version. Atomic replacement still has a brief check/write race with other programs; avoid editing the same file concurrently. Group folders and the selected group’s contents refresh automatically; **Refresh project** rescans manually. All group folders are watched for added images, so new notes also receive their group's template while another group is selected.

Notes use the same in-place Markdown formatting as MDPad, including its default 14 px gap after each paragraph (Enter). Headings, bold, italics, inline code, lists, quotes, and links are styled while editing; source markers reappear on the active line. Enter continues bullet and numbered lists, and Enter on an empty item ends the list. Fenced code appears in a panel with a copy button. Tables render as aligned cells; click a row to edit it, use Tab/Shift+Tab to move between cells, and Enter at the end of a data row to add a row. Formatting preserves the original Markdown on disk.

The top-right Lucide controls minimize, maximize/restore, and close the window. The right panel is visible by default alongside the character notes. Panel widths save automatically when you drag the dividers and are restored the next time you open the app. Drag the top bar to move the window, or double-click it to maximize/restore. Closing still checks that notes are saved.

The right panel's **Birth Year** text field belongs to the selected character and saves immediately. It is stored as a quoted `birth_year` value in YAML front matter at the start of that character's `.md` file. The notes editor shows the Markdown body separately from this metadata. Clearing the field removes the birth year; other front matter is preserved.

Below the relationship lists, **Last Name**, **AKA**, and **Narrator Voice Prompt** save immediately as `last_name`, `aka`, and `narrator_voice_prompt` metadata for the selected character. The voice prompt supports multiple lines. Clearing a field removes its metadata entry.

Under **Linked**, hover over the **+** in the upper-right corner to open a searchable, scrollable character picker (clicking the button also works). Click a character to link immediately, or search and press Enter to choose the first match. The picker excludes the selected character and existing links. Links save immediately to both characters' front matter as a JSON array, which is also valid YAML: `linked: ["Alice", "Bob"]`. Linking Alice to Bob also links Bob to Alice. Right-click a linked name and choose **Remove** to remove both ends, or double-click a name to open that character. Notes and other metadata are preserved. Linked sets appear consecutively in the left tree, including chains of links, and remain grouped after reopening the project.

The **Child** box below Linked uses the same **+** picker, double-click navigation, and right-click **Remove** action. Adding Bob as Alice's child puts Bob in Alice's Child list and Alice in Bob's **Parent** list; it does not put Alice in Bob's Child list. Children also appear directly under their parent in the character tree, indented half a tab (10 pixels) per generation. The tree updates immediately and restores this layout when reopened. Each character has one tree row. Parents who share a child appear together at the same level above their children; shared children are indented below the last parent in that group. Adding another parent also links the co-parents to each other in **Linked**. Removing a parent relationship preserves those links, which can be removed separately from **Linked**. Parent appears above Child automatically when a character has parents. To add a parent directly for a character with no parents, click the group icon beside **+** in the Child header to reveal a Parent box, then use its **+** picker. The manually revealed box is remembered for that character. Right-click the Parent box header or list and choose **Remove Parent list** to hide the box; this choice is remembered and preserves the parent relationships. Use the group icon to show it again. Relationships save immediately as `children` and `parents` arrays in both characters' notes; removing from either side updates the other side and preserves Linked relationships.

The character's name appears above the Notes editor. Each character’s age appears beside their name in the left character tree as **XX**, calculated as Current Year minus Birth Year. Ages update immediately when either year changes. The age is omitted when Birth Year is empty or is not a whole number.

**Open folder** opens the project in your file manager. Settings are stored through Qt in your user configuration directory.

Hover over the calendar icon beside **Open folder** to open the current-year selector. Scroll through the years and click one to select it; the list extends in either direction as you scroll. The selection starts at today's year and is remembered between sessions. Moving away dismisses the pop-up; clicking the icon or using the keyboard also opens it.

| Shortcut | Action |
| --- | --- |
| Ctrl+, | Project settings |
| Ctrl+F | Search characters |
| Ctrl+S | Retry saving notes |
| Ctrl++ / Ctrl+- | Enlarge / shrink note text (remembered between launches; Ctrl+= also enlarges) |
| Ctrl+\ | Collapse repeated spaces and consecutive newlines |
| Ctrl+/ | Remove Markdown bullet and numbered list markers |
| F5 | Refresh project |

The text cleanup shortcuts apply to selected text, or the whole note when nothing is selected. Changes autosave and can be undone with Ctrl+Z.

## Verify

```bash
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
```

Tests use temporary projects and never write to your real character notes.
