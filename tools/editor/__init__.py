"""The level editor (python editor.py [map], ninja-editor): the one place where levels are made and polished.

    app.py         the window: the view, the mouse and the keys, playing, drawing it all
    levels.py      the open levels: files, places in the campaign, names, medal times
    words.py       what the player reads: the texts of the hints, the line on the level's card
    actions.py     what can be done with a level: brush, selection, objects, marks, checks
    commands.py    every command with its key, for the keys, the key list and the command palette
    mouse.py       the tools: what the mouse does in the level
    panels.py      the sides of the window: palette, elements, properties, level, checks, keys
    pages.py       what opens over the level: level browser, new level, questions, command palette
    ui.py          theme, fonts and the controls the panels are made of

    document.py    the level being edited: every change is a step that can be undone; its file
    selection.py   what is selected, and moving, copying, mirroring and deleting it; stamps
    catalog.py     what a level is made of: the palette and the properties of each object
    look.py        the level as the game draws it, under the tools
    tiles.py       the level as plain tiles, at any zoom (the other look)
    overlays.py    what is drawn over the level: handles, notes, hints, reach, findings
    play.py        playing the level in the editor, from the mouse
    route.py       route mode: the stops of the planner's route
    checks.py      what follows from the level while it is drawn: findings, changes
    diff.py        what a level has that its last commit had not
    jobs.py        work in other processes: planning a route, making a level ready

The editor writes map files (scripts/map_format.py) and, for a level's name, story, place
and medal times, data/levels.json (tools/campaign.py). What it checks, the tests check too
(tools/worlds/lint.py). The guide for people: docs/level-editor.md.
"""
