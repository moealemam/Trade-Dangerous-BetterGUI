Trade Dangerous GUI
===================

The GUI is a window (or a browser page) around the same commands as the `trade`
command line. Anything it does, the command line can do too: the terminal button
beside **Run** shows the exact command for what you have filled in.

Getting started
---------------

The first time you open it, a short guide asks four things:

1. **Where prices come from.** Community prices (EDDBlink) are the usual choice.
   "Everything from Spansh" also brings systems, stations and prohibited goods.
2. **Your journal folder.** Leave it blank to have it found automatically.
   Switch on *Follow the game* to keep your location, credits and cargo up to date
   while you play.
3. **Your ship.** Cargo capacity and laden jump range, which every route needs.
4. When the first import finishes, it offers to **plan your first route**.

Every answer can be changed later (Import, Settings, the ship profile). To see the
guide again on a fresh install, use *Show the setup guide again* in Settings.

The tools
---------

| Tool | What it does |
| --- | --- |
| Home | Where you are, data age, quick actions and your recent searches |
| Run | Plans a multi-hop trade route for your ship |
| Direct Trade | The best trades between two places |
| Nav | The jumps between two systems |
| Buy / Sell | Where to buy or sell a commodity |
| Local | Systems and stations near a system |
| Market | One station's prices |
| Browse | A page for a station, a system or a commodity |
| Old Data | Stations whose prices need refreshing |
| Import / Export / Maintenance | Look after your data |

Click any system, station or commodity name in a result to open a menu of things
to do with it. **Open … page** starts with its Browse page.

Presets
-------

The bookmark button beside **Run** saves the whole form under a name, such as
"Big hauler loop". Loading a preset replaces the form. A preset does not include
your ship or commander details, so it works with any ship profile. Presets are
kept per tool.

Equivalent command and option help
----------------------------------

* The terminal button shows the command line for the current form, ready to copy.
  Arguments with spaces are in double quotes.
* The help button lists the command-line options the form sets, with the text the
  command itself gives for each.

Keyboard
--------

| Keys | Action |
| --- | --- |
| Ctrl+1 to Ctrl+9 (or Alt+1 to Alt+9) | Switch tool |
| Enter in a form field | Run |
| Esc | Cancel the running job |
| Tab / Shift+Tab | Move between controls; tooltips open when a control has focus |

The first two Tab stops are *Skip to the form* and *Skip to the results*.
Text and status colours meet WCAG AA contrast in both themes, and animation is
reduced if your system asks for that.

Where things are kept
---------------------

Settings, presets, ship profiles and history are in `tradegui_state.json` in your
Trade Dangerous data folder. Maintenance shows where that folder is.
