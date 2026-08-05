/* ═══════════════════════════════════════════════════════════════════
   桜の花咲く頃に · Main application controller (v5, step-driven)

   Drives the whole client:
     · setup screen (pick your girl + player count, spin up the game)
     · the turn loop — steps NPCs ONE AT A TIME via /api/game/step_npc so
       every action is animated (portrait + voice bubble + narration)
     · phase / climax transition banners
     · the human's own turn (gift / date / confess / breakup / cards / skill)
     · every kind of reaction window (confession, free-confession, festival
       nomination, school-trip night-talk, event choices, incoming attacks)

   Contracts it relies on (all verified against the backend):
     - get_state_for_player does NOT return current_actor_index → we compute
       `current_actor_index_for_ui = turn_order.indexOf(current_actor)`.
     - UI.highlightTargets() reads `UI.els.myPanel.dataset.meId` → we set it.
   ═══════════════════════════════════════════════════════════════════ */

const NPC_BEAT = 1450;       // ms a single NPC action lingers on stage
const SKILL_CHARS = ['urara', 'ran', 'haruka', 'tsubasa'];
const sleep = ms => new Promise(r => setTimeout(r, ms));

const App = {
  gameId: null,
  humanId: null,
  state: null,
  characters: null,       // {cid: meta} from /api/characters
  _selectedId: null,

  _myTurn: false,         // gate: are human controls live?
  _busy: false,           // gate: an async action / reaction is mid-flight
  _armed: null,           // { kind:'action'|'gift'|'card', act?, card?, rule? }
  _looping: false,
  _seen: {},              // cid → # of chat mentions already viewed (unread badges)

  /* ───────────────────────── boot ───────────────────────── */
  async init() {
    UI.init();
    this._wireStaticControls();
    await this._renderSetup();
  },

  _wireStaticControls() {
    document.getElementById('start-btn')
      .addEventListener('click', () => this._startGame());
    document.getElementById('replay-btn')
      .addEventListener('click', () => location.reload());

    this.actBtns = document.getElementById('action-buttons');
    this.actBtns.querySelectorAll('.act-btn').forEach(btn => {
      btn.addEventListener('click', () => this._onActionButton(btn.dataset.act));
    });
    document.getElementById('end-turn-btn')
      .addEventListener('click', () => this._endTurn());

    const pc = document.getElementById('pc-range');
    pc.addEventListener('input', () => {
      document.getElementById('pc-val').textContent = pc.value + ' 人';
    });
  },

  /* ─────────────────────── setup screen ─────────────────────── */
  async _renderSetup() {
    const grid = document.getElementById('char-grid');
    try {
      this.characters = await api.getCharacters();
    } catch (e) {
      grid.innerHTML = '<p class="setup-err">无法连接后端，请先运行 <code>python backend/app.py</code>。</p>';
      return;
    }
    if (!this.characters || !Object.keys(this.characters).length) {
      grid.innerHTML = '<p class="setup-err">没有可用角色数据。</p>';
      return;
    }

    grid.innerHTML = '';
    Object.values(this.characters).forEach(c => {
      const card = document.createElement('button');
      card.className = 'char-pick';
      card.dataset.cid = c.id;
      card.innerHTML = `
        <img src="${Assets.character(c.id)}" alt="${c.name_cn}"
             onerror="this.style.visibility='hidden'">
        <div class="cp-name">${c.name_cn}</div>
        <div class="cp-role">${c.identity}</div>`;
      card.addEventListener('click', () => this._selectChar(c.id));
      grid.appendChild(card);
    });
  },

  _selectChar(cid) {
    this._selectedId = cid;
    document.querySelectorAll('.char-pick').forEach(el =>
      el.classList.toggle('selected', el.dataset.cid === cid));

    const c = this.characters[cid];
    const $ = id => document.getElementById(id);
    $('detail-img').src = Assets.character(cid);
    $('detail-img').onerror = function () { this.style.visibility = 'hidden'; };
    $('detail-name').textContent = `${c.name_cn}${c.name_jp ? ' · ' + c.name_jp : ''}`;
    $('detail-identity').textContent = c.identity || '';
    const thr = c.confess_threshold == null
      ? '表白无需魅力门槛' : `表白魅力门槛 ${c.confess_threshold}`;
    $('detail-stats').textContent = `初始魅力 ${c.initial_charm} · ${thr}`;
    $('detail-skill').textContent = `【${c.skill_name}】${c.skill_desc || ''}`;
    $('detail-personality').textContent = c.personality || '';
    $('setup-detail').hidden = false;
    document.getElementById('start-btn').disabled = false;
  },

  async _startGame() {
    if (!this._selectedId) return;
    this.humanId = this._selectedId;

    const others = Object.keys(this.characters).filter(id => id !== this.humanId);
    for (let i = others.length - 1; i > 0; i--) {       // Fisher–Yates
      const j = Math.floor(Math.random() * (i + 1));
      [others[i], others[j]] = [others[j], others[i]];
    }
    const total = parseInt(document.getElementById('pc-range').value, 10) || 6;
    const ids = [this.humanId, ...others.slice(0, total - 1)];
    this.playerCount = ids.length;

    const btn = document.getElementById('start-btn');
    btn.disabled = true; btn.textContent = '入学中…';
    let res;
    try {
      res = await api.newGame(this.humanId, ids);
    } catch (e) {
      alert('连接后端失败，请确认已运行 python backend/app.py');
      btn.disabled = false; btn.textContent = '开始游戏';
      return;
    }
    if (!res || res.error) {
      alert('创建游戏失败：' + (res && res.error ? res.error : '未知错误'));
      btn.disabled = false; btn.textContent = '开始游戏';
      return;
    }

    this.gameId = res.game_id;
    this.state = res.state;

    document.getElementById('setup-screen').hidden = true;
    document.getElementById('game-screen').hidden = false;
    UI.els.myPanel.dataset.meId = this.humanId;
    UI.els.myPanel.dataset.cid = this.humanId;

    this._render();
    UI.enableActions(false);
    await this._showBriefing();
    await UI.banner('序章 · 入学式', `${YEAR_CN[this.state.year]} · ${this.state.season_cn}`);
    UI.showNarration(`${this.playerCount}名少女的命运在樱花树下交织。在毕业之前，赢得她的心。`);
    this._loop();
  },

  /* ─────────────────── full snapshot render ─────────────────── */
  _railHandlers() {
    return {
      seen: this._seen,
      onRowClick: (cid) => this._onRowClick(cid),
      onCardDrop: (cardId, source, cid) => this._onCardDrop(cardId, source, cid),
    };
  },
  _handHandlers() {
    return {
      onCardClick: (card, source) => this._onCardClick(card, source),
      onDragStart: () => { if (this._myTurn) UI.showTargetHint('拖到一名少女身上使用'); },
      onDragEnd: () => UI.hideTargetHint(),
    };
  },

  _render() {
    const s = this.state;
    if (!s) return;
    s.current_actor_index_for_ui = (s.turn_order || []).indexOf(s.current_actor);
    UI.renderTopBar(s);
    UI.setActor(s.current_actor_name, s.current_actor === this.humanId);
    UI.setScene(sceneForState(s));
    UI.renderRail(s, this._railHandlers());
    UI.els.myPanel.dataset.meId = this.humanId;
    UI.renderHand(s, this._handHandlers());
    UI.setActionButtons(s, {});
    UI.renderLog(s.log);
  },

  /** Light refresh after an action/reaction (no scene swap, no log reset). */
  _renderSoft() {
    const s = this.state;
    if (!s) return;
    s.current_actor_index_for_ui = (s.turn_order || []).indexOf(s.current_actor);
    UI.renderTopBar(s);
    UI.setActor(s.current_actor_name, s.current_actor === this.humanId);
    UI.renderRail(s, this._railHandlers());
    UI.els.myPanel.dataset.meId = this.humanId;
    UI.renderHand(s, this._handHandlers());
    UI.setActionButtons(s, {});
  },

  /* ─────────────────────── the turn loop ─────────────────────── */
  async _loop() {
    if (this._looping) return;
    this._looping = true;
    try {
      while (true) {
        const s = this.state;

        if (s.phase === 'game_over') { await this._end(); return; }

        if (s.pending_reaction) {
          await this._handleReaction(s.pending_reaction);
          continue;                 // state refreshed inside; re-evaluate
        }

        const myActor = s.current_actor === this.humanId;
        const canAct = (s.my_action_points > 0) || !s.my_gift_used;
        if (myActor && canAct) { this._beginHumanTurn(); return; }

        // Otherwise drive the game forward one step.
        let r;
        try {
          r = await api.stepNpc(this.gameId);
        } catch (e) {
          UI.showNarration('⚠ 与后端通信失败，请检查服务。');
          return;
        }
        if (r.error) { UI.showNarration('⚠ ' + r.error); return; }
        this.state = r.state;
        const keepGoing = await this._applyStep(r);
        if (!keepGoing) return;
      }
    } finally {
      this._looping = false;
    }
  },

  /** React to one step_npc result. Returns true to keep looping. */
  async _applyStep(r) {
    switch (r.status) {
      case 'skip':
        return true;

      case 'npc_acted': {
        UI.setActor(r.actor_name, false);
        UI.showPortrait(r.actor);
        if (r.voice_line) UI.showSpeech(r.actor_name, r.voice_line);
        else UI.hideSpeech();
        if (r.new_log && r.new_log.length) {
          UI.appendLog(r.new_log);
          this._scanGiftPopup(r.new_log);
          const last = r.new_log[r.new_log.length - 1];
          UI.showNarration(typeof last === 'object' ? last.text : last);
        }
        this._renderSoft();
        await sleep(NPC_BEAT);
        UI.clearPortraitSpeaking();
        // If the NPC confessed to / attacked the human, r.state carries the
        // pending_reaction; the loop will pick it up next iteration.
        return true;
      }

      case 'advanced': {
        UI.hideSpeech(); UI.hideNarration();
        const s = r.state;
        await UI.banner(YEAR_CN[s.year] || ('第' + s.year + '年'),
                        `${s.season_cn}学期`);
        this._render();
        return true;
      }

      case 'climax': {
        UI.hideSpeech(); UI.hideNarration();
        const [sub, title] = this._climaxBanner(r);
        await UI.banner(sub, title, true);
        this._render();
        return true;        // any pending_reaction handled on next loop pass
      }

      case 'human_turn':
        this._render();
        this._beginHumanTurn();
        return false;

      case 'pending':
        this._render();
        return true;        // loop picks up pending_reaction

      case 'game_over':
        await this._end(r.summary);
        return false;

      default:
        return true;
    }
  },

  _climaxBanner(r) {
    const ev = (r.climax && r.climax.event) || '';
    const s = r.state;
    const date = `${YEAR_CN[s.year] || s.year} · ${s.season_cn}`;
    if (ev === 'cultural_festival') return [date, '🌸 文化祭'];
    if (ev === 'school_trip')       return [date, '🏝 修学旅行'];
    if (ev === 'graduation')        return ['毕业', '🎓 毕业典礼'];
    return [date, '✨ 特别活动'];
  },

  /* ─────────────────── human turn handling ─────────────────── */
  /** One-shot goal briefing shown before the first banner. */
  _showBriefing() {
    return UI.modal({
      title: '你的目标',
      bodyHTML: `
        <div class="briefing">
          <p class="bf-formula">毕业时的得分　＝　<b>你对伴侣的好感</b>　＋　<b>伴侣的魅力</b></p>
          <p>单身则只算你自己的魅力。所以你既要<b>真心</b>，也要<b>抢赢</b>——
             最有魅力的人是全场共同的目标，而打压她的魅力，等于打压你未来的分数。</p>
          <ul>
            <li><b>三年 × 四个学期</b>，每个学期你有 <b>2 点行动点</b> 与 <b>1 次免费送礼</b></li>
            <li>行动点可用于：约会、表白、出牌、分手、发动技能</li>
            <li>被攻击时可以打出<b>防御卡</b>反应，不消耗行动点</li>
            <li>另外 <b>${this.playerCount - 1}</b> 人由 <b>AI</b> 扮演：各有性格与记忆，会记住你对她们做过什么</li>
          </ul>
        </div>`,
      actions: [{ label: '入学', value: 'ok' }],
    });
  },

  _beginHumanTurn() {
    this._myTurn = true;
    this._armed = null;
    this._render();
    UI.setActor(this.state.my_character.name, true);
    UI.enableActions(true);
    UI.clearTargets();
    UI.hideTargetHint();
    const ap = this.state.my_action_points;
    const giftHint = this.state.my_gift_used ? '' : '（本回合还能免费送一次礼物）';
    const first = !this._hadTurn;
    this._hadTurn = true;
    UI.showNarration(first
      ? `轮到你了 · 行动点 ${ap}${giftHint}。点左侧联系人可约会/表白，点手牌可出牌，完成后按右上「结束回合」。`
      : `轮到你了 · 行动点 ${ap}${giftHint}。送礼 / 约会 / 表白 / 出牌，或结束回合。`);
    this._showHint();
  },

  /** Ask the backend heuristic engine what it would do in your seat. */
  _showHint() {
    api.getHint(this.gameId, this.humanId).then(r => {
      if (this._myTurn && r && r.hint) UI.showTargetHint('💡 建议：' + r.hint);
    }).catch(() => {});
  },

  _endHumanControls() {
    this._myTurn = false;
    this._armed = null;
    UI.enableActions(false);
    UI.armActionButton(null, false);
    UI.armCard(null, false);
    UI.clearTargets();
    UI.hideTargetHint();
    UI.pulseEndTurn(false);
  },

  _onActionButton(act) {
    if (!this._myTurn || this._busy) return;
    if (act === 'breakup') { this._confirmBreakup(); return; }
    if (act === 'skill')   { this._useSkill(); return; }
    if (act === 'consult') { this._consultUrara(); return; }   // costs a card, not AP

    // date / confess → arm + highlight eligible targets
    if (this.state.my_action_points < 1) {
      UI.showNarration('行动点不足。'); return;
    }
    if (this._armed && this._armed.kind === 'action' && this._armed.act === act) {
      this._disarm(); return;                       // toggle off
    }
    this._armed = { kind: 'action', act };
    UI.armActionButton(act, true);
    UI.armCard(null, false);

    const cids = this._eligibleFor(act);
    if (!cids.length) {
      UI.showNarration(act === 'confess'
        ? '现在没有可以表白的对象。' : '没有可选择的对象。');
      this._disarm(); return;
    }
    UI.highlightTargets(cids);
    UI.showTargetHint(act === 'confess' ? '点击你要表白的人' : '点击你要约会的人');
  },

  _eligibleFor(act) {
    const s = this.state;
    return Object.keys(s.all_characters).filter(cid => {
      if (cid === this.humanId) return false;
      if (act === 'confess' && s.all_characters[cid].has_partner) return false;
      return true;
    });
  },

  _disarm() {
    this._armed = null;
    UI.armActionButton(null, false);
    UI.armCard(null, false);
    UI.clearTargets();
    UI.hideTargetHint();
  },

  /* ---- cards ---- */
  _onCardClick(card, source) {
    if (!this._myTurn || this._busy) return;

    if (source === 'equip') { this._unequip(card); return; }

    if (card.type === 'gift') { this._armGift(card, source); return; }

    if (card.type === 'equip') {            // wear it (self, 1 AP)
      this._spend(() => api.doAction(this.gameId, this.humanId, 'play_card',
        { card_id: card.id }));
      return;
    }

    if (card.type === 'defense') {
      UI.showNarration('防御卡会在你被攻击时自动可用，无需主动打出。');
      return;
    }

    const rule = cardRule(card);
    if (rule.confessCard) {
      UI.showNarration(`「${card.name}」请在【表白】时附带使用。`);
      return;
    }

    if (this.state.my_action_points < 1) { UI.showNarration('行动点不足。'); return; }

    if (rule.target) {                       // needs a victim
      if (this._armed && this._armed.kind === 'card' && this._armed.card.id === card.id) {
        this._disarm(); return;
      }
      this._armed = { kind: 'card', card, rule };
      UI.armCard(card.id, true);
      UI.armActionButton(null, false);
      UI.highlightTargets(Object.keys(this.state.all_characters).filter(c => c !== this.humanId));
      UI.showTargetHint(`选择「${card.name}」的目标`);
    } else {                                 // self / global card
      this._spend(() => api.doAction(this.gameId, this.humanId, 'play_card',
        { card_id: card.id }));
    }
  },

  _armGift(card, source) {
    const s = this.state;
    const free = !s.my_gift_used;
    if (!free && s.my_action_points < 1) {
      UI.showNarration('本回合已送过礼物，且行动点不足。'); return;
    }
    if (this._armed && this._armed.kind === 'gift' && this._armed.card.id === card.id) {
      this._disarm(); return;
    }
    this._armed = { kind: 'gift', card, source, free };
    UI.armCard(card.id, true);
    UI.armActionButton(null, false);
    UI.highlightTargets(Object.keys(s.all_characters).filter(c => c !== this.humanId));
    UI.showTargetHint(free ? '点击赠送对象（免费）' : '点击赠送对象（消耗 1 行动点）');
  },

  _onCardDrop(cardId, source, cid) {
    if (!this._myTurn || this._busy) return;
    const card = this._findCard(cardId);
    if (!card) return;

    if (source === 'equip') { return; }                 // ignore drops of worn items
    if (card.type === 'equip') {                        // drop onto self = wear
      if (cid === this.humanId)
        this._spend(() => api.doAction(this.gameId, this.humanId, 'play_card', { card_id: card.id }));
      return;
    }
    if (cid === this.humanId) {                          // self isn't a valid target for these
      UI.showNarration('不能对自己使用这张卡。');
      return;
    }
    if (card.type === 'gift') { this._armGift(card, source); this._resolveTarget(cid); return; }
    if (card.type === 'defense') return;

    const rule = cardRule(card);
    if (rule.confessCard) {
      UI.showNarration(`「${card.name}」请在【表白】时附带使用。`); return;
    }
    if (!rule.target) {                                 // self card dropped anywhere → just play
      this._spend(() => api.doAction(this.gameId, this.humanId, 'play_card', { card_id: card.id }));
      return;
    }
    this._armed = { kind: 'card', card, rule };
    this._resolveTarget(cid);
  },

  /* ---- a target row was chosen ---- */
  _onRowClick(cid) {
    if (this._busy) return;
    if (cid === this.humanId) return;                 // tapping yourself does nothing here
    // If a card/gift/action is armed, the tap selects a target (legacy drag/arm path).
    if (this._armed) {
      if (!this._myTurn) return;
      this._resolveTarget(cid);
      return;
    }
    // Otherwise open the phone chat with this contact.
    this._openContact(cid);
  },

  /* ── phone: open a contact's chat sheet ── */
  _mentionsOf(cid) {
    const name = this.state.all_characters[cid] && this.state.all_characters[cid].name;
    if (!name) return 0;
    return (this.state.log || []).filter(e => e && e.text && e.text.includes(name)).length;
  },

  _openContact(cid) {
    const s = this.state;
    const c = s.all_characters[cid];
    if (!c) return;
    const myName = s.my_character.name;

    // Build the conversation thread from log lines that involve this contact.
    const thread = (s.log || [])
      .filter(e => e && e.text && e.text.includes(c.name))
      .slice(-40)
      .map(e => {
        const txt = e.text.replace(/^\[[^\]]*\]\s*/, '');       // drop [Y# season] tag
        // crude "who's speaking": a quoted line from the contact reads as their message
        const isQuote = txt.indexOf('「') > -1;
        const fromContact = isQuote && txt.startsWith(c.name);
        const fromMe = isQuote && txt.startsWith(myName);
        return { text: txt, me: fromMe, sys: !fromContact && !fromMe };
      });

    const canAct = this._myTurn && !this._busy;
    const ap = s.my_action_points || 0;
    const isPartner = s.my_partner === cid;
    const uraraHere = !!s.all_characters['urara'];

    const actions = [
      { label: '🎁 送礼物', disabled: !canAct,
        onClick: () => { UI.closeContactSheet(); this._giftPicker(cid); } },
      { label: '💑 约会', disabled: !canAct || ap < 1,
        onClick: () => { UI.closeContactSheet(); this._armed = { kind: 'action', act: 'date' }; this._resolveTarget(cid); } },
      { label: '💌 表白', disabled: !canAct || ap < 1 || c.has_partner,
        onClick: () => { UI.closeContactSheet(); this._confessFlow(cid); } },
      { label: '🃏 出牌', disabled: !canAct || ap < 1,
        onClick: () => { UI.closeContactSheet(); this._playCardPicker(cid); } },
    ];
    if (uraraHere && s.my_character.id !== 'urara' && cid !== 'urara') {
      actions.push({ label: '🕵 向乌拉拉打听TA', cls: 'wide', disabled: !canAct,
        onClick: () => { UI.closeContactSheet(); this._consultAbout(cid); } });
    }
    if (isPartner) {
      actions.push({ label: '💔 分手', cls: 'wide danger', disabled: !canAct,
        onClick: () => { UI.closeContactSheet(); this._confirmBreakup(); } });
    }

    const metaBits = [c.identity, `魅力 ${c.charm}`];
    if (s.my_favor_book && s.my_favor_book[cid] != null) metaBits.push(`你的好感 ${s.my_favor_book[cid]}`);
    if (c.has_partner) metaBits.push('已有交往');

    UI.openContactSheet({
      cid, name: c.name, meta: metaBits.join(' · '), avatarId: cid,
      thread, actions,
    });

    // mark this contact's chat as read → clears the unread badge on next render
    this._seen[cid] = this._mentionsOf(cid);
    this._renderSoft();
  },

  /* pick a gift card to give to cid */
  async _giftPicker(cid) {
    const s = this.state;
    const gifts = [...(s.my_hand || []), ...(s.my_gifts || [])].filter(c => c.type === 'gift');
    if (!gifts.length) { UI.showNarration('你没有可赠送的礼物卡。'); this._beginHumanTurn(); return; }
    const name = s.all_characters[cid].name;
    const pick = await this._pickOneCard('🎁 送礼物', `挑一张礼物送给「${name}」。`, gifts);
    if (!pick) { this._beginHumanTurn(); return; }
    const card = this._findCard(pick);
    this._armed = { kind: 'gift', card, source: 'hand', free: !s.my_gift_used };
    this._resolveTarget(cid);
  },

  /* pick a target-type card to play on cid */
  async _playCardPicker(cid) {
    const s = this.state;
    const playable = (s.my_hand || []).filter(c => {
      if (c.type === 'gift' || c.type === 'defense' || c.type === 'equip') return false;
      const r = cardRule(c);
      return r && r.target && !r.confessCard;
    });
    if (!playable.length) { UI.showNarration('你没有可对TA出的牌。'); this._beginHumanTurn(); return; }
    const name = s.all_characters[cid].name;
    const pick = await this._pickOneCard('🃏 出牌', `选一张牌对「${name}」使用。`, playable);
    if (!pick) { this._beginHumanTurn(); return; }
    const card = this._findCard(pick);
    this._armed = { kind: 'card', card, rule: cardRule(card) };
    this._resolveTarget(cid);
  },

  /* consult 乌拉拉 specifically about cid (skips the target picker) */
  async _consultAbout(cid) {
    const s = this.state;
    const hand = s.my_hand || [];
    if (!hand.length) { UI.showNarration('你手里没有可支付给乌拉拉的牌。'); this._beginHumanTurn(); return; }
    const name = s.all_characters[cid].name;
    const payId = await this._pickOneCard('💰 支付情报费',
      `给乌拉拉一张牌，换取「${name}」本回合的全部动向。`, hand);
    if (!payId) { this._beginHumanTurn(); return; }
    this._busy = true;
    this._endHumanControls();
    let res;
    try {
      res = await api.doAction(this.gameId, this.humanId, 'consult_urara',
        { target_id: cid, price_card_id: payId });
    } catch (e) { res = { success: false, error: '与后端通信失败。' }; }
    this._busy = false;
    if (res && res.state) this.state = res.state;
    if (res && res.new_log && res.new_log.length) UI.appendLog(res.new_log);
    if (!res || res.success === false) {
      UI.showNarration('⚠ ' + ((res && res.error) || '打听失败'));
      this._beginHumanTurn();
      return;
    }
    const lines = (res.activities || [])
      .map(a => `<div style="padding:7px 2px;border-bottom:1px solid rgba(255,255,255,.08)">${a}</div>`)
      .join('');
    await UI.modal({
      title: `🔍 ${res.target_name} · 本回合动向`,
      bodyHTML: `<div style="font-size:14px;line-height:1.5">${lines || '（无）'}</div>
                 <p style="opacity:.55;font-size:12px;margin-top:12px">已记入右侧事件记录，可随时回看。</p>`,
      actions: [{ label: '知道了', value: 'ok', cls: 'primary' }],
    });
    this._beginHumanTurn();
    UI.showNarration(res.message || '情报到手。');
  },

  /* surface a phone popup when the human receives a gift */
  _scanGiftPopup(newLog) {
    if (!newLog || !newLog.length) return;
    const myName = this.state && this.state.my_character && this.state.my_character.name;
    if (!myName) return;
    for (const e of newLog) {
      const t = (typeof e === 'string') ? e : (e && e.text);
      if (t && t.includes(`送给了${myName}`)) {
        UI.showGiftPopup(t.replace(/^\[[^\]]*\]\s*/, ''), '🎁');
        break;
      }
    }
  },

  async _resolveTarget(cid) {
    const a = this._armed;
    if (!a) return;

    if (a.kind === 'action' && a.act === 'date') {
      this._disarm();
      return this._spend(() => api.doAction(this.gameId, this.humanId, 'date', { to_id: cid }));
    }
    if (a.kind === 'action' && a.act === 'confess') {
      this._disarm();
      return this._confessFlow(cid);
    }
    if (a.kind === 'gift') {
      const fromAction = !a.free;
      this._disarm();
      return this._spend(() => api.doAction(this.gameId, this.humanId, 'give_gift',
        { card_id: a.card.id, to_id: cid, from_action: fromAction }));
    }
    if (a.kind === 'card') {
      const card = a.card, rule = a.rule;
      if (rule.secondary) {
        const others = Object.keys(this.state.all_characters)
          .filter(c => c !== cid)
          .map(c => ({ id: c, name: c === this.humanId
                          ? `${this.state.all_characters[c].name}（你）`
                          : this.state.all_characters[c].name,
                       sub: `魅力 ${this.state.all_characters[c].charm}` }));
        this._disarm();
        const sec = await UI.pickCharacter({
          title: card.name, prompt: '再选择关联对象（第二目标，可以选你自己）', characters: others });
        if (!sec) { UI.showNarration('已取消。'); return; }
        return this._spend(() => api.doAction(this.gameId, this.humanId, 'play_card',
          { card_id: card.id, target_id: cid, secondary_target: sec }));
      }
      this._disarm();
      return this._spend(() => api.doAction(this.gameId, this.humanId, 'play_card',
        { card_id: card.id, target_id: cid }));
    }
  },

  async _confessFlow(cid) {
    const confessCards = (this.state.my_hand || [])
      .filter(c => c.name === '告白书' || c.name === '血书');
    let useCardId = null;
    if (confessCards.length) {
      const actions = confessCards.map(c => ({ label: `附带「${c.name}」`, value: c.id, cls: 'primary' }));
      actions.push({ label: '直接表白', value: '', cls: 'ghost' });
      const choice = await UI.modal({
        title: `向 ${this.state.all_characters[cid].name} 表白`,
        bodyHTML: `<p style="opacity:.75;font-size:13px">可附带一张表白卡增强效果，或直接表白。</p>`,
        actions, rowActions: true,
      });
      useCardId = choice || null;
    }
    return this._spend(() => api.doAction(this.gameId, this.humanId, 'confess',
      { to_id: cid, use_card_id: useCardId }));
  },

  _confirmBreakup() {
    if (!this.state.my_partner) return;
    UI.modal({
      title: '确认分手',
      bodyHTML: `<p>与 <b>${this.state.all_characters[this.state.my_partner]?.name || 'TA'}</b> 分手将消耗 2 行动点，双方进入心碎状态。</p>`,
      actions: [
        { label: '💔 确认分手', value: 'yes', cls: 'primary' },
        { label: '再想想', value: 'no', cls: 'ghost' },
      ], rowActions: true,
    }).then(v => {
      if (v === 'yes') this._spend(() => api.doAction(this.gameId, this.humanId, 'breakup', {}));
    });
  },

  _unequip(card) {
    this._spend(() => api.doAction(this.gameId, this.humanId, 'unequip', { card_id: card.id }));
  },

  /* ---- run a human action, fold result back in, then continue the loop ---- */
  async _spend(fn) {
    if (this._busy) return;
    this._busy = true;
    this._endHumanControls();
    let res;
    try {
      res = await fn();
    } catch (e) {
      this._busy = false;
      UI.showNarration('⚠ 操作失败，请重试。');
      this._beginHumanTurn();
      return;
    }
    this._busy = false;

    if (res && res.error) {
      UI.showNarration('⚠ ' + res.error);
      if (res.state) { this.state = res.state; }
      this._beginHumanTurn();            // let them try again
      return;
    }

    if (res.state) this.state = res.state;
    if (res.new_log && res.new_log.length) UI.appendLog(res.new_log);
    const msg = res.message || res.feedback;
    if (msg) UI.showNarration(msg);
    if (res.accepted) { UI.showPortrait(this.humanId); UI.flashLove(); }
    this._renderSoft();

    // Decide whether the human keeps acting or the loop drives on.
    const s = this.state;
    if (s.pending_reaction) { this._loop(); return; }
    const stillMine = s.current_actor === this.humanId &&
                      ((s.my_action_points > 0) || !s.my_gift_used);
    if (stillMine) { this._beginHumanTurn(); }
    else { this._loop(); }
  },

  _endTurn() {
    if (!this._myTurn || this._busy) return;
    this._spend(() => api.doAction(this.gameId, this.humanId, 'pass_turn', {}));
  },

  /* ─────────────────────── skills ─────────────────────── */
  async _useSkill() {
    const id = this.state.my_character.id;
    if (!SKILL_CHARS.includes(id)) { UI.showNarration('你的角色没有主动技能。'); return; }
    if (this.state.my_action_points < 1 && id !== 'tsubasa') {
      UI.showNarration('行动点不足。'); return;
    }
    if (id === 'haruka') return this._skillSelfModify();
    if (id === 'ran')    return this._skillSteal();
    if (id === 'urara')  return this._skillSellInfo();
    if (id === 'tsubasa') {
      UI.showNarration('七海翼的能力会在三年级自动觉醒（复制目标的表白门槛），无需主动使用。');
    }
  },

  async _skillSelfModify() {
    const cands = Object.keys(this.state.all_characters)
      .filter(c => c !== this.humanId)
      .map(c => ({ id: c, name: this.state.all_characters[c].name,
                   sub: `当前好感 ${this.state.my_favor_book?.[c] ?? 0}` }));
    const target = await UI.pickCharacter({
      title: '月見遥 · 自我催眠', prompt: '选择要调整你对其好感的对象', characters: cands });
    if (!target) return;
    const delta = await UI.modal({
      title: '调整方向',
      bodyHTML: `<p>对 <b>${this.state.all_characters[target].name}</b> 的好感如何变化？</p>`,
      actions: [
        { label: '＋5 好感', value: '5', cls: 'primary' },
        { label: '－5 好感', value: '-5', cls: 'ghost' },
      ], rowActions: true,
    });
    if (delta == null) return;
    this._spend(() => api.doAction(this.gameId, this.humanId, 'self_modify',
      { target_id: target, delta: parseInt(delta, 10) }));
  },

  async _skillSteal() {
    const cands = Object.keys(this.state.all_characters)
      .filter(c => c !== this.humanId)
      .map(c => ({ id: c, name: this.state.all_characters[c].name,
                   sub: `手牌 ${this.state.other_hand_counts?.[c] ?? '?'} 张` }));
    const victim = await UI.pickCharacter({
      title: '黒澤蘭 · 强取豪夺', prompt: '选择要查看并抢夺手牌的对象', characters: cands });
    if (!victim) return;

    this._busy = true; this._endHumanControls();
    let look;
    try { look = await api.doAction(this.gameId, this.humanId, 'steal_cards', { victim_id: victim }); }
    catch (e) { this._busy = false; UI.showNarration('⚠ 操作失败。'); this._beginHumanTurn(); return; }
    this._busy = false;
    if (look.error) { UI.showNarration('⚠ ' + look.error); this._beginHumanTurn(); return; }
    if (look.state) this.state = look.state;
    if (look.new_log) UI.appendLog(look.new_log);

    const hand = look.victim_hand || [];
    if (!hand.length) {
      UI.showNarration('对方没有手牌可抢。'); this._renderSoft();
      this._afterMaybeContinue(); return;
    }
    const picks = await this._pickUpToN(`抢夺 ${this.state.all_characters[victim].name} 的手牌`,
      '最多选择 2 张带走', hand, 2);
    const res = await api.doAction(this.gameId, this.humanId, 'steal_cards_confirm',
      { victim_id: victim, card_ids: picks });
    if (res.state) this.state = res.state;
    if (res.new_log) UI.appendLog(res.new_log);
    if (res.message) UI.showNarration(res.message);
    this._renderSoft();
    this._afterMaybeContinue();
  },

  async _skillSellInfo() {
    const all = Object.keys(this.state.all_characters).filter(c => c !== this.humanId);
    const buyers = all.map(c => ({ id: c, name: this.state.all_characters[c].name,
      sub: this.state.all_characters[c].is_npc ? 'AI' : '玩家' }));
    const buyer = await UI.pickCharacter({
      title: '乌拉拉 · 情报贩卖', prompt: '把情报卖给谁？', characters: buyers });
    if (!buyer) return;
    const subjects = all.filter(c => c !== buyer).map(c => ({ id: c,
      name: this.state.all_characters[c].name, sub: `魅力 ${this.state.all_characters[c].charm}` }));
    const subject = await UI.pickCharacter({
      title: '情报对象', prompt: '透露谁的心动情报？', characters: subjects });
    if (!subject) return;
    this._spend(() => api.doAction(this.gameId, this.humanId, 'sell_info',
      { buyer_id: buyer, info_target: subject, info_type: 'crush' }));
  },

  /* ── 与乌拉拉沟通: pay 乌拉拉 a card to learn a target's activity this turn ── */
  async _consultUrara() {
    if (!this._myTurn || this._busy) return;
    const all = Object.keys(this.state.all_characters).filter(c => c !== this.humanId);
    const targets = all.map(c => ({
      id: c, name: this.state.all_characters[c].name,
      sub: this.state.all_characters[c].is_npc ? 'AI' : '玩家' }));
    const target = await UI.pickCharacter({
      title: '🕵 与乌拉拉沟通',
      prompt: '想打听谁这一回合的动向？（对方本回合未行动则无情报）',
      characters: targets });
    if (!target) return;

    const hand = this.state.my_hand || [];
    if (!hand.length) { UI.showNarration('你手里没有可支付给乌拉拉的牌。'); return; }
    const tName = this.state.all_characters[target].name;
    const payId = await this._pickOneCard('💰 支付情报费',
      `给乌拉拉一张牌，换取「${tName}」本回合的全部动向。`, hand);
    if (!payId) return;

    this._busy = true;
    this._endHumanControls();
    let res;
    try {
      res = await api.doAction(this.gameId, this.humanId, 'consult_urara',
        { target_id: target, price_card_id: payId });
    } catch (e) {
      res = { success: false, error: '与后端通信失败，请检查服务。' };
    }
    this._busy = false;

    if (res && res.state) this.state = res.state;
    if (res && res.new_log && res.new_log.length) UI.appendLog(res.new_log);

    if (!res || res.success === false) {
      // No charge when the target simply hasn't acted yet — they keep their card.
      UI.showNarration('⚠ ' + ((res && res.error) || '打听失败'));
      this._beginHumanTurn();
      return;
    }

    const lines = (res.activities || [])
      .map(a => `<div style="padding:7px 2px;border-bottom:1px solid rgba(255,255,255,.08)">${a}</div>`)
      .join('');
    await UI.modal({
      title: `🔍 ${res.target_name} · 本回合动向`,
      bodyHTML: `<div style="font-size:14px;line-height:1.5">${lines || '（无）'}</div>
                 <p style="opacity:.55;font-size:12px;margin-top:12px">已记入右侧事件记录，可随时回看。</p>`,
      actions: [{ label: '知道了', value: 'ok', cls: 'primary' }],
    });
    this._beginHumanTurn();
    UI.showNarration(res.message || '情报到手。');
  },

  _afterMaybeContinue() {
    const s = this.state;
    if (s.pending_reaction) { this._loop(); return; }
    const stillMine = s.current_actor === this.humanId &&
                      ((s.my_action_points > 0) || !s.my_gift_used);
    if (stillMine) this._beginHumanTurn(); else this._loop();
  },

  /** pick exactly one card (returns its id, or null if cancelled). */
  _pickOneCard(title, prompt, cards) {
    if (typeof CardRender !== 'undefined') CardRender.hideAllTooltips();
    return new Promise(resolve => {
      const body = document.createElement('div');
      body.innerHTML = `<p style="opacity:.75;font-size:13px">${prompt}</p>`;
      const list = document.createElement('div');
      list.className = 'modal-list';
      cards.forEach(c => {
        const item = document.createElement('button');
        item.className = 'ml-item';
        item.innerHTML = `<img src="${Assets.card(c.id)}" onerror="this.style.visibility='hidden'">
          <div><div class="ml-name">${c.name}</div>
          <div class="ml-sub">${CARD_TYPE_CN[c.type] || ''}</div></div>`;
        item.onclick = () => { UI.closeModal(); resolve(c.id); };
        list.appendChild(item);
      });
      body.appendChild(list);
      UI.els.modalTitle.textContent = title;
      UI.els.modalBody.innerHTML = '';
      UI.els.modalBody.appendChild(body);
      UI.els.modalActions.className = 'modal-actions';
      UI.els.modalActions.innerHTML = '';
      const cancel = document.createElement('button');
      cancel.className = 'modal-btn ghost';
      cancel.textContent = '取消';
      cancel.onclick = () => { UI.closeModal(); resolve(null); };
      UI.els.modalActions.appendChild(cancel);
      UI.els.modalRoot.hidden = false;
    });
  },

  /** generic "pick up to N cards" modal built on the basic modal. */
  _pickUpToN(title, prompt, cards, n) {
    if (typeof CardRender !== 'undefined') CardRender.hideAllTooltips();
    return new Promise(resolve => {
      const chosen = new Set();
      const body = document.createElement('div');
      body.innerHTML = `<p style="opacity:.75;font-size:13px">${prompt}</p>`;
      const list = document.createElement('div');
      list.className = 'modal-list';
      cards.forEach(c => {
        const item = document.createElement('button');
        item.className = 'ml-item';
        item.innerHTML = `<img src="${Assets.card(c.id)}" onerror="this.style.visibility='hidden'">
          <div><div class="ml-name">${c.name}</div>
          <div class="ml-sub">${CARD_TYPE_CN[c.type] || ''}</div></div>`;
        item.onclick = () => {
          if (chosen.has(c.id)) { chosen.delete(c.id); item.classList.remove('selected'); }
          else if (chosen.size < n) { chosen.add(c.id); item.classList.add('selected'); }
          done.textContent = `带走选中（${chosen.size}/${n}）`;
        };
        list.appendChild(item);
      });
      body.appendChild(list);
      UI.els.modalTitle.textContent = title;
      UI.els.modalBody.innerHTML = '';
      UI.els.modalBody.appendChild(body);
      UI.els.modalActions.className = 'modal-actions';
      UI.els.modalActions.innerHTML = '';
      const done = document.createElement('button');
      done.className = 'modal-btn primary';
      done.textContent = `带走选中（0/${n}）`;
      done.onclick = () => { UI.closeModal(); resolve([...chosen]); };
      UI.els.modalActions.appendChild(done);
      UI.els.modalRoot.hidden = false;
    });
  },

  /* ─────────────────── reaction windows ─────────────────── */
  async _handleReaction(p) {
    this._endHumanControls();
    UI.hideTargetHint();

    const type = p.type;
    const ee = p.event_effect;
    let res = null;

    if (type === 'confession') {
      UI.showPortrait(p.attacker_id);
      const choice = await UI.modal({
        title: `${p.attacker_name} 的告白`,
        bodyHTML: `<p><b>${p.attacker_name}</b>${p.attacker_identity ? '（' + p.attacker_identity + '）' : ''} 向你表白了！</p>
                   <p style="opacity:.7;font-size:13px">${p.card_effect || ''}</p>`,
        actions: [
          { label: '💗 接受', value: 'accept', cls: 'primary' },
          { label: '🙅 拒绝', value: 'reject', cls: 'ghost' },
        ], rowActions: true,
      });
      UI.hideSpeech();
      res = await api.react(this.gameId, this.humanId, { eventChoice: choice });

    } else if (type === 'free_confess_window') {
      const cands = (p.eligible_targets || []).map(cid => ({ id: cid,
        name: this.state.all_characters[cid]?.name || cid,
        sub: `魅力 ${this.state.all_characters[cid]?.charm ?? '?'}` }));
      const where = p.phase === 'festival' ? '后夜祭的烟火下' : '毕业典礼上';
      const pick = await UI.pickCharacter({
        title: p.card_name || '自由表白',
        prompt: `${where}，你可以零行动点向一人表白（取消＝放弃）。`,
        characters: cands });
      res = await api.react(this.gameId, this.humanId, { eventChoice: pick || 'skip' });

    } else if (ee === 'climax_festival_nominate') {
      const cands = Object.keys(this.state.all_characters)
        .filter(c => c !== this.humanId)
        .map(c => ({ id: c, name: this.state.all_characters[c].name,
                     sub: `魅力 ${this.state.all_characters[c].charm}` }));
      let pick = await UI.pickCharacter({
        title: '文化祭 · 提名',
        prompt: '秘密提名一位想与之共游文化祭的人。互相提名 → 好感大涨。',
        characters: cands });
      if (!pick) pick = cands[Math.floor(Math.random() * cands.length)].id;  // nomination is mandatory
      res = await api.react(this.gameId, this.humanId, { eventChoice: pick });

    } else if (ee === 'school_trip_night_talk') {
      const other = this.state.all_characters[p.other_id];
      UI.showPortrait(p.other_id);
      const choice = await UI.modal({
        title: `修学旅行 · 第${p.night || ''}夜`,
        bodyHTML: `<p>夜深了，<b>${other ? other.name : 'TA'}</b> 邀你彻夜长谈……</p>
                   <p style="opacity:.7;font-size:13px">${p.card_effect || ''}</p>`,
        actions: [
          { label: '🌙 接受夜谈（+12 好感）', value: 'accept', cls: 'primary' },
          { label: '😴 婉拒', value: 'reject', cls: 'ghost' },
        ], rowActions: true,
      });
      res = await api.react(this.gameId, this.humanId, { eventChoice: choice });

    } else if (ee === 'player_choice_charm_or_draw') {
      const choice = await UI.modal({
        title: p.card_name || '抉择',
        bodyHTML: `<p style="opacity:.8;font-size:13px">${p.card_effect || ''}</p>`,
        actions: [
          { label: '✨ 提升魅力', value: 'charm', cls: 'primary' },
          { label: '🃏 抽卡', value: 'draw', cls: 'ghost' },
        ], rowActions: true,
      });
      res = await api.react(this.gameId, this.humanId, { eventChoice: choice });

    } else if (ee === 'player_choice_skip_or_draw') {
      const choice = await UI.modal({
        title: p.card_name || '抉择',
        bodyHTML: `<p style="opacity:.8;font-size:13px">${p.card_effect || ''}</p>`,
        actions: [
          { label: '🃏 抽卡', value: 'draw', cls: 'primary' },
          { label: '跳过', value: 'skip', cls: 'ghost' },
        ], rowActions: true,
      });
      res = await api.react(this.gameId, this.humanId, { eventChoice: choice });

    } else {
      // generic incoming attack (mind / relation card aimed at the human)
      UI.showPortrait(p.attacker_id);
      const defenses = (this.state.my_hand || []).filter(c => c.type === 'defense');
      const actions = defenses.map(c => ({ label: `🛡 ${c.name}`, value: 'def:' + c.id, cls: 'primary' }));
      actions.push({ label: '承受这次攻击', value: 'take', cls: 'ghost' });
      const choice = await UI.modal({
        title: `${p.attacker_name || '有人'} 的攻击`,
        bodyHTML: `<p><b>${p.attacker_name || '有人'}</b> 对你使用了 <b>${p.card_name || '一张卡'}</b>！</p>
                   <p style="opacity:.7;font-size:13px">${p.card_effect || ''}</p>
                   ${defenses.length ? '' : '<p style="opacity:.6;font-size:12px">（你没有可用的防御卡）</p>'}`,
        actions,
      });
      if (choice && choice.indexOf('def:') === 0) {
        res = await api.react(this.gameId, this.humanId,
          { useDefense: true, defenseCardId: choice.slice(4) });
      } else {
        res = await api.react(this.gameId, this.humanId, { useDefense: false });
      }
    }

    // fold the reaction result back in
    if (res && res.error) { UI.showNarration('⚠ ' + res.error); }
    if (res && res.state) this.state = res.state;
    if (res && res.new_log && res.new_log.length) UI.appendLog(res.new_log);
    const msg = res && (res.message || res.feedback);
    if (msg) UI.showNarration(msg);
    if (res && res.accepted) { UI.showPortrait(this.humanId); UI.flashLove(); }
    UI.hideSpeech();
    this._renderSoft();
    await sleep(300);
  },

  /* ─────────────────────── end ─────────────────────── */
  async _end(summary) {
    this._endHumanControls();
    UI.hideSpeech(); UI.hideNarration();
    if (!summary) {
      try { summary = await api.getEndSummary(this.gameId); }
      catch (e) { summary = { winner: null, winner_name: '—', ranking: [] }; }
    }
    UI.showEnd(summary, this.humanId);
  },

  /* ─────────────────────── helpers ─────────────────────── */
  _findCard(cardId) {
    const s = this.state;
    return (s.my_hand || []).find(c => c.id === cardId)
        || (s.my_gifts || []).find(c => c.id === cardId)
        || (s.my_equipped || []).find(c => c.id === cardId)
        || null;
  },
};

document.addEventListener('DOMContentLoaded', () => App.init());
