# Your first trip

Unzip the game. Open a terminal in the folder with `main.py`. Run `python3 main.py` on Mac or Linux. On Windows, try `py main.py`. Use Python 3.10 or newer.

Type one line at a time. Press Enter after each line. Try `HELP` for tips. Use `LOOK` to see the way out.

## Meet your seed

Type `BOND`. Pick a new name for your seed. Try Fern. Now try these steps.

```text
LOOK
INVOKE TRASH
SCAVENGE
SCAVENGE
EAST
NORTH
CHECK SKERRY
SWITCH EXPLORER
SOUTH
SOUTH
```

You are back at the edge of your home. Look for a light with the words “White Steps.”

## Find a gift in the sun

```text
SEEK WHITE STEPS
NORTH
LOOK FEATHER
TAKE FEATHER
SOUTH
SEEK HOME
```

Pick one. You can't do both.

- `KEEP FEATHER` helps you make things. Get +1 on your first craft roll at home each day.
- `FEED FEATHER` gives your seed six motes. You use motes to travel.

Type `SAVE`, then `QUIT`. Start the game again. Pick your seed and check your choice.

## Bring a friend home

Try `SEEK DEAD SHIP` from the edge. Use `LOOK`. Who is here? If you find a friend, try `RECRUIT` with their name. Use `HELP` to learn the moves. Type `DONE` when you reach your goal. If the talk goes wrong, `QUIT` ends the talk.

Go back to the spot where you came in. Use `SEEK HOME`. Try `SWITCH STEWARD`. Use `ASSIGN` with a name and a job, like `ASSIGN EMMY SALVAGE` if Emmy joined you.

## Grow a new seed

For a garden, you need a friend, basic tools and a wild plant. The build uses the plant. Save two more to grow. If the space is free, try `BUILD GARDEN NORTH OF JUNKYARD`.

Have reef grain and wheat? Try this. A cross uses up **both plants**. You get one to three seeds.

```text
PLANT REEF 1
PLANT WHEAT 2
CROSS 1 WITH 2
```

Each new seed has a tag. Use the tag you see. For the first seed, try `PROBE S001`, then `PLANT S001 1`. Use `PROBE PLOT 1` to check its traits. Type `REST` to let a day pass. Check the plot each day. When the crop is ripe, type `HARVEST`.

## Share one keyboard

Once day one starts, type `PLAYERS 3` for three people. Pick 2, 3 or 4.
Each player gets a number. The prompt shows whose turn it is.

- `PASS` gives the next player your turn. Use `PASS 2` to pick player 2.
  You stay in the same spot. Time stands still.
- `SWITCH STEWARD` or `SWITCH EXPLORER` lets you take the other role.
  It is still your turn. You can all play the same role.
- `PLAYERS` shows the turn, role and place. Finish a fight or a choice first
  if you want to pass.
- In a talk, use `SAVE AND QUIT` to stop and keep your place. This works
  when you play alone too. On the recruit board, `QUIT` ends the talk.
- At the main prompt, `QUIT` saves the turn. Pick that world next time. If fewer people come
  back, set the new count. Use `PLAYERS 1` to play alone.

## Play live on one computer

Open one window for the host. Run `python3 live.py host`. On Windows,
use `py` in place of `python3`. Pick a live world or start one.
Play the opening once. On day one, the host shows a code.

1. Keep that window open. Each player opens a new terminal in the game folder.
2. Run `python3 live.py join`. Pick a free number from 1 to 4. Type the code.
   You won't see it as you type.
3. Each player has a prompt. You share one home and two roles.
   Use `SWITCH STEWARD` or `SWITCH EXPLORER`. Your friends keep their roles.
   If two of you play the same role, you share its spot and pack.
4. Take one step at a time. If a friend moves you or starts a new day,
   check the new prompt. Your old move will not run.
5. Type `LEAVE` to drop out. Join with the same number to come back.
   A fight, talk, pack choice or boost can hold a turn. Use that seat
   to finish it. While you wait, `LOOK` still shows your room.
   If the seat is free, a friend can join with that number.
   To change seats, type `LEAVE` first. Then join again.

The host saves each move. To stop, press Ctrl-C in the host window.
Run the host again and pick the world. Use the new code. Live games
stay in `saves/live`, apart from games you play on one keyboard.

This first version needs one computer. You see the world when you act.
You do not see all the text from other players. Keep the code private.
