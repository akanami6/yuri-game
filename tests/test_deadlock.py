"""Quick deadlock test: cultural festival → resolve → advance → no re-trigger."""
import requests, json

B = "http://localhost:5000"

def api(p, m="POST", **k):
    if m == "POST":
        r = requests.post(B + p, json=k, timeout=30)
    else:
        r = requests.get(B + p, params=k, timeout=30)
    return r.json()

# Create game
chars = api("/api/characters", m="GET")
cids = list(chars.keys())[:8]

print("Creating game...")
g = api("/api/game/new", human_character_id="haruka", character_ids=cids)
gid = g["game_id"]
s = g["state"]
print(f"Game {gid} created, year={s['year']} season={s['season']}")

# Force advance to trigger festival
for _ in range(30):
    s = api("/api/game/state", m="GET", game_id=gid, player_id="haruka")
    if s.get("pending_reaction"):
        print(f"Pending reaction: {s['pending_reaction'].get('event_effect')}")
        break
    waiting = [cid for cid, p in s.get("players", {}).items()
               if p.get("action_points", 0) > 0 and cid != "haruka"]
    for npc in waiting[:5]:
        api("/api/game/action", game_id=gid, player_id=npc, action_type="pass_turn", params={})
    api("/api/game/advance_turn", game_id=gid, player_id="haruka")

# Resolve festival nomination
s = api("/api/game/state", m="GET", game_id=gid, player_id="haruka")
print(f"Before resolve: year={s['year']} season={s['season']}")
r = api("/api/game/react", game_id=gid, player_id="haruka",
        use_defense=False, event_choice="sakuranoin")
print(f"Resolve: {r.get('success', r.get('error', '?'))}")
s = api("/api/game/state", m="GET", game_id=gid, player_id="haruka")
print(f"After resolve: year={s['year']} season={s['season']}")

# Try to advance — should NOT re-trigger festival
for i in range(15):
    waiting = [cid for cid, p in s.get("players", {}).items()
               if p.get("action_points", 0) > 0 and cid != "haruka"]
    for npc in waiting[:5]:
        api("/api/game/action", game_id=gid, player_id=npc, action_type="pass_turn", params={})
    r = api("/api/game/advance_turn", game_id=gid, player_id="haruka")
    if r.get("climax"):
        print(f"DEADLOCK at iteration {i}: {r['climax']['event']} "
              f"year={r['state']['year']} season={r['state']['season']}")
        break
    if r.get("game_over"):
        print(f"GAME OVER at iteration {i}")
        break
    s = api("/api/game/state", m="GET", game_id=gid, player_id="haruka")
    print(f"  Step {i}: year={s['year']} season={s['season']} phase={s['phase']}")
else:
    print("PASS: No deadlock — festival did not re-trigger!")
