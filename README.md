# Clicker

An auto-clicker for games that **clicks pictures you choose**.

You take a picture of something in your game, for example the golden cookie in
Cookie Clicker or a "collect reward" button in an AFK game. The program then
watches your screen and clicks that thing every time it pops up.

## Using Clicker

Everything happens in the Clicker window:

1. Open your game and wait for the thing you want clicked to appear.
2. Click **+ Add picture**. The screen freezes - drag a box around the thing and
   let go. It appears in the **Pictures to click** list.
3. Click **▶ Start**. The dot turns green and Clicker clicks your pictures
   whenever they appear. Click **■ Stop** to stop.

The window also shows how often each picture was clicked, lets you remove a
picture (✕), and has an **Activity** list of everything Clicker did.
Clicker never clicks inside its own window - move it out of the way of the game.

### Settings (in the window)

| Setting | What it does |
|---------|--------------|
| **Match strictness** | How alike something must look to your picture. Lower it if pop-ups are missed; raise it if wrong things get clicked. |
| **Check the screen every** | How often the screen is searched (0.25 - 2 seconds). |
| **Move the mouse back after clicking** | Puts your mouse back where it was after each click. |

### Keys

These work even while your game is the active window:

| Key | What it does |
|-----|--------------|
| **F8**  | Add picture (Esc or right-click cancels) |
| **F9**  | Start / stop |
| **F10** | Quit |

**Emergency stop:** push your mouse into the **top-left corner** of the screen.

## Easiest: download Clicker.exe (no Python needed)

1. On the GitHub page for this project, click **Releases** (on the right side).
2. Under the newest version, click **Clicker.exe** to download it.
3. Put `Clicker.exe` in its own folder (e.g. `Documents\ClickerApp`).
   Your pictures are saved in a `targets` folder next to the exe.
4. Double-click `Clicker.exe`. The Clicker window opens.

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

The Clicker window opens - see **Using Clicker** above.

## Your pictures are deleted when Clicker closes

Whether you press F10, click the window's X, log off or shut down the computer,
the `targets` folder with your pictures is deleted, so each time you start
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
- Pop-ups hidden behind the Clicker window cannot be seen - keep it to the side.
- Things not getting clicked? Lower **Match strictness** a little (e.g. 75%).
  Wrong things getting clicked? Raise it (e.g. 92%).
- The starting values of the settings are at the top of `main.py`, with explanations.

## Be fair

Use this in single-player and idle games. Many online/multiplayer games forbid
auto-clickers in their rules and can ban your account for using them.

## How it works (for the curious)

- `tkinter` (built into Python) draws the Clicker window.
- `pynput` listens for the F8/F9/F10 keys.
- `Pillow` takes screenshots and saves your pictures.
- `OpenCV` slides each picture over the screenshot and scores how similar every
  spot is (this is called *template matching*).
- If the best score is high enough, `pyautogui` clicks the centre of that spot.
