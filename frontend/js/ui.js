/* ═══ UI rendering layer ═══ */

const SCENE_ROTATION = ['classroom', 'schoolyard', 'library', 'cafeteria', 'rooftop'];

function sceneForState(s) {
  if (s.pending_reaction) {
    const ee = s.pending_reaction.event_effect;
    if (ee === 'climax_festival_nominate') return 'festival';
    if (ee === 'school_trip_night_talk') return 'onsen';
  }
  if (s.phase === 'game_over') return 'ceremony';
  if (s.year === 1 && s.season === 'autumn') return 'festival';
  if (s.year === 2 && s.season === 'autumn') return 'onsen';
  if (s.year === 3 && s.season === 'winter') return 'ceremony';
  return SCENE_ROTATION[(s.turn_index || 0) % SCENE_ROTATION.length];
}

const YEAR_CN = { 1: '一年级', 2: '二年级', 3: '三年级' };

const UI = {
  els: {},
  _currentScene: null,
  _currentPortrait: null,

  init() {
    const $ = id => document.getElementById(id);
    this.els = {
      tbDate: $('tb-date'), apDots: $('ap-dots'), tbActor: $('tb-actor'),
      endTurnBtn: $('end-turn-btn'), logToggle: $('log-toggle'),
      charList: $('char-list'), myImg: $('my-img'), myName: $('my-name'),
      myCharm: $('my-charm'), myPanel: $('my-panel'),
      sceneLayer: $('scene-layer'), portraitLayer: $('portrait-layer'),
      speech: $('speech-bubble'), speechText: $('speech-text'),
      narration: $('narration'), narrationText: $('narration-text'),
      targetHint: $('targeting-hint'),
      logList: $('log-list'), logRail: $('log-rail'),
      actionButtons: $('action-buttons'), handCards: $('hand-cards'),
      phaseBanner: $('phase-banner'), pbSub: $('pb-sub'), pbTitle: $('pb-title'),
      modalRoot: $('modal-root'), modalTitle: $('modal-title'),
      modalBody: $('modal-body'), modalActions: $('modal-actions'),
      contactSheet: $('contact-sheet'), csBack: $('cs-back'),
      csAvatar: $('cs-avatar'), csName: $('cs-name'), csMeta: $('cs-meta'),
      csThread: $('cs-thread'), csActions: $('cs-actions'),
      giftPop: $('gift-pop'), gpEmoji: $('gp-emoji'), gpText: $('gp-text'),
    };
    this.spawnPetals(document.getElementById('petals'), 16);
    this.els.logToggle.addEventListener('click', () => this.els.logRail.classList.toggle('open'));
    if (this.els.csBack) this.els.csBack.addEventListener('click', () => this.closeContactSheet());
  },

  /* ── petals ── */
  spawnPetals(container, n) {
    if (!container) return;
    container.innerHTML = '';
    for (let i = 0; i < n; i++) {
      const p = document.createElement('div');
      p.className = 'petal';
      p.style.left = Math.random() * 100 + 'vw';
      const dur = 7 + Math.random() * 9;
      p.style.animationDuration = dur + 's';
      p.style.animationDelay = -Math.random() * dur + 's';
      const sc = 0.6 + Math.random() * 0.9;
      p.style.transform = `scale(${sc})`;
      p.style.opacity = (0.4 + Math.random() * 0.45).toFixed(2);
      container.appendChild(p);
    }
  },

  /* ── top bar ── */
  renderTopBar(s) {
    this.els.tbDate.textContent = `${YEAR_CN[s.year] || s.year} · ${s.season_cn}`;
    const ap = s.my_action_points || 0;
    const initial = Math.max(ap, 2);
    let dots = '';
    for (let i = 0; i < initial; i++) dots += `<span class="ap-dot${i < ap ? '' : ' spent'}"></span>`;
    this.els.apDots.innerHTML = dots;
  },

  setActor(name, isMine) {
    const el = this.els.tbActor;
    el.classList.toggle('my-turn', !!isMine);
    el.textContent = isMine ? '▶ 你的回合' : (name ? `⏳ ${name} 行动中…` : '准备中…');
  },

  /* ── character rail ── */
  renderRail(s, handlers) {
    // my-panel
    const me = s.my_character;
    this.els.myImg.src = Assets.character(me.id);
    this.els.myName.textContent = me.name;
    const thr = me.confess_threshold == null ? '无门槛' : `表白≥${me.confess_threshold}`;
    this.els.myCharm.textContent = `魅力 ${me.charm} · ${thr}`;
    const myPos = s.turn_order ? s.turn_order.indexOf(me.id) : -1;
    this.els.myPanel.classList.toggle('acting-self', myPos === s.turn_order.length ? false : false);

    // other characters
    const list = this.els.charList;
    list.innerHTML = '';
    const order = s.turn_order || [];
    Object.keys(s.all_characters).forEach(cid => {
      if (cid === me.id) return;
      const c = s.all_characters[cid];
      const pos = order.indexOf(cid);
      const acted = pos > -1 && pos < s.current_actor_index_for_ui;
      const acting = cid === s.current_actor;

      const row = document.createElement('div');
      row.className = 'char-row';
      row.dataset.cid = cid;
      if (acting) row.classList.add('acting');
      else if (acted) row.classList.add('acted');

      const favor = (s.my_favor_book && s.my_favor_book[cid] != null) ? s.my_favor_book[cid] : 0;
      const pct = Math.max(0, Math.min(100, favor));
      const neg = favor < 0;
      const tags = [];
      if (c.is_npc) tags.push('<span class="cr-tag npc">AI</span>');
      if (c.has_partner) tags.push('<span class="cr-tag couple">♥交往</span>');
      if (c.heartbreak) tags.push('<span class="cr-tag heartbreak">💔</span>');

      // unread badge: visible log lines mentioning this contact since last opened
      const seen = (handlers.seen && handlers.seen[cid]) || 0;
      const mentions = (s.log || []).filter(e => e && e.text && e.text.includes(c.name)).length;
      const unread = Math.max(0, mentions - seen);
      const badge = unread > 0 ? `<span class="cr-badge">${unread > 9 ? '9+' : unread}</span>` : '';

      row.innerHTML = `
        ${badge}
        <img class="cr-avatar" src="${Assets.character(cid)}" alt="${c.name}" onerror="this.style.visibility='hidden'">
        <div class="cr-main">
          <div class="cr-name">${c.name} ${tags.join('')}</div>
          <div class="cr-role">${c.identity} · 魅力 ${c.charm}</div>
          <div class="favor-line">
            <span class="favor-label">你对TA的好感</span>
            <span class="favor-val ${neg ? 'neg' : ''}">${favor}</span>
          </div>
          <div class="favor-track">
            <div class="favor-fill ${neg ? 'neg' : ''}" style="width:${neg ? Math.min(100, -favor) : pct}%"></div>
          </div>
        </div>`;

      row.addEventListener('click', () => handlers.onRowClick && handlers.onRowClick(cid, row));
      this._wireDrop(row, cid, handlers);
      list.appendChild(row);
    });

    // my-panel as a drop / self target
    this._wireDrop(this.els.myPanel, me.id, handlers);
    this.els.myPanel.onclick = () => handlers.onRowClick && handlers.onRowClick(me.id, this.els.myPanel);
  },

  _wireDrop(el, cid, handlers) {
    el.addEventListener('dragover', (e) => {
      if (!handlers.onCardDrop) return;
      e.preventDefault(); el.classList.add('drop-hover');
    });
    el.addEventListener('dragleave', () => el.classList.remove('drop-hover'));
    el.addEventListener('drop', (e) => {
      e.preventDefault(); el.classList.remove('drop-hover');
      const cardId = e.dataTransfer.getData('text/card-id');
      const source = e.dataTransfer.getData('text/card-source');
      if (cardId && handlers.onCardDrop) handlers.onCardDrop(cardId, source, cid);
    });
  },

  setTargetable(cids, on) {
    document.querySelectorAll('.char-row, .my-panel').forEach(row => {
      const cid = row.dataset.cid || (row === this.els.myPanel ? this.els.myName.dataset.cid : null);
    });
    // simpler: iterate rows by data-cid; my-panel handled via flag
    document.querySelectorAll('.char-row').forEach(row => {
      row.classList.toggle('targetable', on && cids.includes(row.dataset.cid));
    });
    const meId = this.els.myImg.getAttribute('data-cid');
  },

  highlightTargets(cids) {
    document.querySelectorAll('.char-row').forEach(row => {
      row.classList.toggle('targetable', cids.includes(row.dataset.cid));
    });
    this.els.myPanel.classList.toggle('targetable', cids.includes(this.els.myPanel.dataset.meId));
  },

  clearTargets() {
    document.querySelectorAll('.char-row, .my-panel').forEach(r => r.classList.remove('targetable', 'drop-hover'));
  },

  /* ── hand ── */
  renderHand(s, handlers) {
    const wrap = this.els.handCards;
    if (typeof CardRender !== 'undefined') CardRender.hideAllTooltips();
    wrap.innerHTML = '';
    const cards = [];
    (s.my_hand || []).forEach(c => cards.push([c, 'hand']));
    (s.my_gifts || []).forEach(c => cards.push([c, 'gift']));
    (s.my_equipped || []).forEach(c => cards.push([c, 'equip']));

    if (!cards.length) { wrap.classList.add('empty'); return; }
    wrap.classList.remove('empty');

    const n = cards.length;
    cards.forEach(([card, source], i) => {
      const el = CardRender.make(card, source);
      // fan rotation
      const mid = (n - 1) / 2;
      const rot = (i - mid) * Math.min(5, 26 / n);
      const lift = Math.abs(i - mid) * 2;
      el.style.transform = `rotate(${rot}deg) translateY(${lift}px)`;
      CardRender.attachTooltip(el, card);
      el.addEventListener('click', () => handlers.onCardClick && handlers.onCardClick(card, source, el));
      el.addEventListener('dragstart', (e) => {
        el.classList.add('dragging');
        e.dataTransfer.setData('text/card-id', card.id);
        e.dataTransfer.setData('text/card-source', source);
        if (el._hideTip) el._hideTip();
        handlers.onDragStart && handlers.onDragStart(card, source);
      });
      el.addEventListener('dragend', () => { el.classList.remove('dragging'); handlers.onDragEnd && handlers.onDragEnd(); });
      wrap.appendChild(el);
    });
  },

  armCard(cardId, on) {
    document.querySelectorAll('.game-card').forEach(el => {
      el.classList.toggle('armed', on && el.dataset.cardId === cardId);
    });
  },

  setActionButtons(s, handlers) {
    // breakup / date / confess now live inside the phone contact sheet.
    const breakupBtn = this.els.actionButtons.querySelector('[data-act="breakup"]');
    if (breakupBtn) breakupBtn.hidden = !s.my_partner;
    // skill button visibility for skill-using characters
    const skillBtn = this.els.actionButtons.querySelector('[data-act="skill"]');
    const skillChars = ['urara', 'ran', 'haruka', 'tsubasa'];
    if (skillBtn) skillBtn.hidden = !skillChars.includes(s.my_character.id);
    // 与乌拉拉沟通: available to everyone EXCEPT urara herself, and only if
    // urara is actually in this game (she's the information broker you pay).
    const consultBtn = this.els.actionButtons.querySelector('[data-act="consult"]');
    if (consultBtn) {
      const uraraInGame = !!(s.all_characters && s.all_characters['urara']);
      consultBtn.hidden = !(uraraInGame && s.my_character.id !== 'urara');
    }
  },

  enableActions(on) {
    this.els.actionButtons.querySelectorAll('.act-btn').forEach(b => { b.disabled = !on; });
    this.els.endTurnBtn.hidden = !on;
  },

  armActionButton(act, on) {
    this.els.actionButtons.querySelectorAll('.act-btn').forEach(b => {
      b.classList.toggle('armed', on && b.dataset.act === act);
    });
  },

  pulseEndTurn(on) {
    this.els.endTurnBtn.style.animation = on ? 'targetPulse 1s ease-in-out infinite' : '';
  },

  /* ── stage ── */
  setScene(scene) {
    if (scene === this._currentScene) return;
    this._currentScene = scene;
    const layer = this.els.sceneLayer;
    const next = document.createElement('div');
    next.className = 'scene-bg';
    next.style.backgroundImage = `url(${Assets.background(scene)})`;
    layer.appendChild(next);
    requestAnimationFrame(() => next.classList.add('visible'));
    // remove old layers after fade
    const olds = layer.querySelectorAll('.scene-bg');
    if (olds.length > 1) {
      setTimeout(() => {
        for (let i = 0; i < olds.length - 1; i++) olds[i].remove();
      }, 1200);
    }
  },

  showPortrait(charId) {
    if (charId === this._currentPortrait) {
      this.els.portraitLayer.querySelector('.portrait')?.classList.add('speaking');
      return;
    }
    this._currentPortrait = charId;
    const layer = this.els.portraitLayer;
    layer.querySelectorAll('.portrait').forEach(el => {
      el.classList.add('fade-out');
      setTimeout(() => el.remove(), 600);
    });
    if (!charId) return;
    const img = document.createElement('img');
    img.className = 'portrait';
    img.src = Assets.character(charId);
    img.onerror = () => { img.style.visibility = 'hidden'; };
    layer.appendChild(img);
    requestAnimationFrame(() => { img.classList.add('visible'); img.classList.add('speaking'); });
  },

  clearPortraitSpeaking() {
    this.els.portraitLayer.querySelector('.portrait')?.classList.remove('speaking');
  },

  flashLove() {
    const img = this.els.portraitLayer.querySelector('.portrait');
    if (img) { img.classList.add('flash-love'); setTimeout(() => img.classList.remove('flash-love'), 1100); }
  },

  showSpeech(speaker, text) {
    if (!text) { this.hideSpeech(); return; }
    this.els.speech.hidden = false;
    this.els.speech.innerHTML = `<span class="sb-speaker">${speaker || ''}</span><span id="speech-text">${text}</span>`;
    requestAnimationFrame(() => this.els.speech.classList.add('show'));
  },
  hideSpeech() {
    this.els.speech.classList.remove('show');
    setTimeout(() => { if (!this.els.speech.classList.contains('show')) this.els.speech.hidden = true; }, 300);
  },

  showNarration(text) {
    if (!text) { this.hideNarration(); return; }
    this.els.narration.hidden = false;
    this.els.narrationText.textContent = text;
    requestAnimationFrame(() => this.els.narration.classList.add('show'));
  },
  hideNarration() {
    this.els.narration.classList.remove('show');
    setTimeout(() => { if (!this.els.narration.classList.contains('show')) this.els.narration.hidden = true; }, 300);
  },

  showTargetHint(text) {
    if (!text) { this.els.targetHint.hidden = true; return; }
    this.els.targetHint.hidden = false;
    this.els.targetHint.textContent = text;
  },
  hideTargetHint() { this.els.targetHint.hidden = true; },

  /* ── log ── */
  renderLog(entries) {
    const list = this.els.logList;
    list.innerHTML = '';
    (entries || []).forEach(e => list.appendChild(this._logItem(e, false)));
    list.scrollTop = list.scrollHeight;
  },

  appendLog(entries) {
    const list = this.els.logList;
    (entries || []).forEach((e, i) => {
      const item = this._logItem(e, true);
      item.style.animationDelay = (i * 80) + 'ms';
      list.appendChild(item);
    });
    list.scrollTop = list.scrollHeight;
  },

  _logItem(entry, fresh) {
    const item = document.createElement('div');
    const cat = (typeof entry === 'object' && entry.category) ? entry.category : 'system';
    const text = (typeof entry === 'object') ? entry.text : entry;
    item.className = `log-item ${cat}${fresh ? ' fresh' : ''}`;
    item.textContent = text;
    if (fresh) setTimeout(() => item.classList.remove('fresh'), 2500);
    return item;
  },

  /* ── phase banner ── */
  banner(sub, title, isClimax) {
    return new Promise(resolve => {
      const b = this.els.phaseBanner;
      b.classList.toggle('climax', !!isClimax);
      this.els.pbSub.textContent = sub || '';
      this.els.pbTitle.textContent = title || '';
      b.hidden = false; b.classList.remove('out');
      // re-trigger animation
      const inner = b.querySelector('.pb-inner');
      inner.style.animation = 'none'; inner.offsetHeight; inner.style.animation = '';
      setTimeout(() => {
        b.classList.add('out');
        setTimeout(() => { b.hidden = true; b.classList.remove('out'); resolve(); }, 500);
      }, isClimax ? 1700 : 1200);
    });
  },

  /* ── modal ── */
  modal({ title, bodyHTML, actions, rowActions }) {
    return new Promise(resolve => {
      if (typeof CardRender !== 'undefined') CardRender.hideAllTooltips();
      this.els.modalTitle.textContent = title || '';
      this.els.modalBody.innerHTML = bodyHTML || '';
      this.els.modalActions.innerHTML = '';
      this.els.modalActions.className = 'modal-actions' + (rowActions ? ' row' : '');
      (actions || []).forEach(a => {
        const btn = document.createElement('button');
        btn.className = 'modal-btn' + (a.cls ? ' ' + a.cls : '');
        btn.textContent = a.label;
        btn.onclick = () => { this.closeModal(); resolve(a.value); };
        this.els.modalActions.appendChild(btn);
      });
      this.els.modalRoot.hidden = false;
    });
  },

  /** A character-pick modal. Returns chosen cid or null (cancel). */
  pickCharacter({ title, prompt, characters }) {
    return new Promise(resolve => {
      if (typeof CardRender !== 'undefined') CardRender.hideAllTooltips();
      this.els.modalTitle.textContent = title || '选择对象';
      this.els.modalBody.innerHTML = `<p>${prompt || ''}</p>`;
      const listWrap = document.createElement('div');
      listWrap.className = 'modal-list';
      characters.forEach(c => {
        const item = document.createElement('button');
        item.className = 'ml-item';
        item.innerHTML = `<img src="${Assets.character(c.id)}" onerror="this.style.visibility='hidden'">
          <div><div class="ml-name">${c.name}</div><div class="ml-sub">${c.sub || ''}</div></div>`;
        item.onclick = () => { this.closeModal(); resolve(c.id); };
        listWrap.appendChild(item);
      });
      this.els.modalBody.appendChild(listWrap);
      this.els.modalActions.className = 'modal-actions';
      this.els.modalActions.innerHTML = '';
      const cancel = document.createElement('button');
      cancel.className = 'modal-btn ghost'; cancel.textContent = '取消';
      cancel.onclick = () => { this.closeModal(); resolve(null); };
      this.els.modalActions.appendChild(cancel);
      this.els.modalRoot.hidden = false;
    });
  },

  closeModal() { this.els.modalRoot.hidden = true; },

  /* ── phone contact / chat sheet ── */
  // opts: { cid, name, meta, avatarId, thread:[{text,me,sys}], actions:[{label,cls,disabled,onClick}] }
  openContactSheet(opts) {
    if (typeof CardRender !== 'undefined') CardRender.hideAllTooltips();
    this.els.csName.textContent = opts.name || '';
    this.els.csMeta.textContent = opts.meta || '';
    this.els.csAvatar.src = Assets.character(opts.avatarId || opts.cid);
    this.els.csAvatar.onerror = () => { this.els.csAvatar.style.visibility = 'hidden'; };
    this.els.csAvatar.style.visibility = 'visible';

    // thread
    const thread = this.els.csThread;
    thread.innerHTML = '';
    const lines = opts.thread || [];
    if (!lines.length) {
      const e = document.createElement('div');
      e.className = 'cs-empty';
      e.textContent = '还没有任何往来。主动出击吧～';
      thread.appendChild(e);
    } else {
      lines.forEach(l => {
        const b = document.createElement('div');
        b.className = 'cs-bubble' + (l.sys ? ' sys' : (l.me ? ' me' : ''));
        b.textContent = l.text;
        thread.appendChild(b);
      });
    }

    // actions
    const bar = this.els.csActions;
    bar.innerHTML = '';
    (opts.actions || []).forEach(a => {
      const btn = document.createElement('button');
      btn.className = 'cs-btn' + (a.cls ? ' ' + a.cls : '');
      btn.textContent = a.label;
      btn.disabled = !!a.disabled;
      btn.onclick = () => { if (!a.disabled && a.onClick) a.onClick(); };
      bar.appendChild(btn);
    });

    this.els.contactSheet.hidden = false;
    // scroll thread to bottom
    thread.scrollTop = thread.scrollHeight;
  },

  closeContactSheet() {
    if (this.els.contactSheet) this.els.contactSheet.hidden = true;
  },

  isContactSheetOpen() {
    return this.els.contactSheet && !this.els.contactSheet.hidden;
  },

  /* ── gift / notification popup ── */
  showGiftPopup(text, emoji) {
    if (!this.els.giftPop) return;
    this.els.gpText.textContent = text || '';
    this.els.gpEmoji.textContent = emoji || '🎁';
    this.els.giftPop.hidden = false;
    requestAnimationFrame(() => this.els.giftPop.classList.add('show'));
    clearTimeout(this._giftTimer);
    this._giftTimer = setTimeout(() => {
      this.els.giftPop.classList.remove('show');
      setTimeout(() => { this.els.giftPop.hidden = true; }, 300);
    }, 2600);
  },


  /* ── end screen ── */
  showEnd(summary, humanId) {
    document.getElementById('game-screen').hidden = true;
    const end = document.getElementById('end-screen');
    end.hidden = false;
    this.spawnPetals(end.querySelector('.end-petals'), 24);

    const winnerEl = document.getElementById('end-winner');
    const isMe = summary.winner === humanId;
    winnerEl.innerHTML = `优胜者　<b>${summary.winner_name || '—'}</b>${isMe ? '　🎉 那就是你！' : ''}`;

    const rankEl = document.getElementById('end-ranking');
    rankEl.innerHTML = '<div class="rank-rule">得分 ＝ 你对伴侣的好感 ＋ 伴侣的魅力（独身则只计自身魅力）</div>';
    (summary.ranking || []).forEach((r, i) => {
      const row = document.createElement('div');
      row.className = 'rank-row' + (i === 0 ? ' top' : '') + (r.id === humanId ? ' is-me' : '');
      const partner = r.partner_name
        ? `与 ${r.partner_name} · 好感 ${r.favor ?? '?'} ＋ 魅力 ${r.partner_charm ?? '?'} ＝ ${r.score}`
        : `独身 · 自身魅力 ${r.charm ?? '?'} ＝ ${r.score}`;
      row.innerHTML = `
        <div class="rank-pos">${i + 1}</div>
        <div class="rank-body">
          <div class="rank-name">${r.name}${r.id === humanId ? '（你）' : ''}</div>
          <div class="rank-detail">${partner}</div>
        </div>
        <div class="rank-score">${r.score}</div>`;
      rankEl.appendChild(row);
    });
  },
};
