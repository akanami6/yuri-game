/* ═══ API Communication ═══ */
const API_BASE = window.location.origin;

async function _post(path, body) {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  return res.json();
}

const api = {
  getCharacters() {
    return fetch(`${API_BASE}/api/characters`).then(r => r.json());
  },

  newGame(humanCharacterId, characterIds) {
    return _post('/api/game/new', {
      human_character_id: humanCharacterId,
      character_ids: characterIds,
    });
  },

  getState(gameId, playerId) {
    return fetch(`${API_BASE}/api/game/state?game_id=${gameId}&player_id=${playerId}`).then(r => r.json());
  },

  // Advance the game one step (one NPC turn / turn advance / climax / human turn / pending)
  stepNpc(gameId) {
    return _post('/api/game/step_npc', { game_id: gameId });
  },

  doAction(gameId, playerId, actionType, params = {}) {
    return _post('/api/game/action', {
      game_id: gameId, player_id: playerId, action_type: actionType, params,
    });
  },

  // Resolve a pending reaction window.
  // event_choice: 'accept'/'reject' (confession, night talk), a character id or 'skip'
  //               (free-confession), or a character id (festival nomination).
  react(gameId, playerId, { useDefense = false, defenseCardId = null, eventChoice = null } = {}) {
    return _post('/api/game/react', {
      game_id: gameId, player_id: playerId,
      use_defense: useDefense, defense_card_id: defenseCardId, event_choice: eventChoice,
    });
  },

  getHint(gameId, playerId) {
    return fetch(`${API_BASE}/api/game/hint?game_id=${gameId}&player_id=${playerId}`).then(r => r.json());
  },

  getEndSummary(gameId) {
    return fetch(`${API_BASE}/api/game/end_summary?game_id=${gameId}`).then(r => r.json());
  },
};
