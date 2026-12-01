# Clicker

An auto-clicker for games that **clicks pictures you choose**.

You take a picture of something in your game, for example the golden cookie in
Cookie Clicker or a "collect reward" button in an AFK game. The program then
watches your screen and clicks that thing every time it pops up.

## Controls

| Key | What it does |
|-----|--------------|
| **F8**  | Take a picture of something to click: drag a box around it (Esc or right-click cancels) |
| **F9**  | Start / pause watching |
| **F10** | Quit |

**Emergency stop:** push your mouse into the **top-left corner** of the screen.

The keys work even while your game is the active window.

## Easiest: download Clicker.exe (no Python needed)

1. On the GitHub page for this project, click **Releases** (on the right side).
2. Under the newest version, click **Clicker.exe** to download it.
3. Put `Clicker.exe` in its own folder (e.g. `Documents\ClickerApp`).
   Your pictures are saved in a `targets` folder next to the exe.
4. Double-click `Clicker.exe`. A black window opens with messages - keep it open.

Windows may warn "Windows protected your PC" because the exe is not signed by a
company. Click **More info → Run anyway**. School or work computers may block
unknown programs completely - then use the Python way below.

Want the very latest (unreleased) build? Open the **Actions** tab, click the
newest green ✅ **Build Clicker.exe** run and download **Clicker-exe** under
**Artifacts** (you must be logged in to GitHub).

## Making a new release (for the owner)

A release is made by pushing a *version tag*. GitHub then builds the exe,
tests it and publishes it on the Releases page (takes about 5 minutes):

```
git tag v1.0.0
git push origin v1.0.0
```

Use a higher number for each new release: `v1.0.1` for small fixes,
`v1.1.0` for new features, `v2.0.0` for big changes.

## Running with Python instead (Windows)

1. **Install Python** from <https://www.python.org/downloads/>.
   On the first installer screen, tick **"Add python.exe to PATH"**.
   (No admin rights? Choose "Install for me only", or get Python from the Microsoft Store.)
2. Open **PowerShell** (or Command Prompt) and go to this folder:
   ```
   cd Documents\Clicker
   ```
3. Install the libraries the program needs (one time only):
   ```
   python -m pip install -r requirements.txt
   ```

### Starting the program

```
python main.py
```

Then:

1. Open your game and wait for the thing you want clicked to appear.
2. Press **F8**. The screen freezes. Drag a box tightly around the thing and let go.
   The picture is saved in the `targets` folder.
3. Press **F9**. The program now clicks that thing whenever it shows up.

You can add as many pictures as you like while the program is running.

**Your pictures are deleted when the program closes** - whether you press F10,
click the window's X, log off or shut down the computer - so each time you start
with a clean slate. (If the program could not clean up, e.g. after a power cut,
the leftovers are deleted the next time it starts.) Want to keep your pictures
between runs? Run with Python and set `DELETE_PICTURES_ON_EXIT = False` near the
top of `main.py`.

## Tips

- **Pop-ups can appear anywhere.** Every half-second the whole screen is searched
  again from scratch, so it does not matter where a pop-up shows up.
- **Background is ignored.** When you take a picture, the program works out which
  part of your box is the pop-up and makes the rest see-through (open the picture
  in the `targets` folder to see what it kept). This way a pop-up is still found
  when it appears over a different background.
- **Draw the box fairly tight** around the thing - a little background is fine.
- You can also put your own PNG pictures in the `targets` folder. See-through
  parts of a PNG are ignored when searching.
- Play in **windowed** or **borderless** mode. In some "exclusive fullscreen" games
  screenshots come out black, so nothing can be found.
- Only your **main monitor** is watched.
- Settings such as how similar a match must be (`MATCH_THRESHOLD`) and how often
  the screen is checked are at the top of `main.py`, with explanations.
  - Things not getting clicked? Lower `MATCH_THRESHOLD` a little (e.g. `0.75`).
  - Wrong things getting clicked? Raise it (e.g. `0.92`).

## Be fair

Use this in single-player and idle games. Many online/multiplayer games forbid
auto-clickers in their rules and can ban your account for using them.

## How it works (for the curious)

- `pynput` listens for the F8/F9/F10 keys.
- `Pillow` takes screenshots and saves your pictures.
- `OpenCV` slides each picture over the screenshot and scores how similar every
  spot is (this is called *template matching*).
- If the best score is high enough, `pyautogui` clicks the centre of that spot.
