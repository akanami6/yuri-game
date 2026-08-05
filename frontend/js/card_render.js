/* ═══ Card rendering, tooltips & drag-and-drop ═══ */

const Assets = {
  character(id) { return `assets/characters/${id}.svg`; },
  background(scene) { return `assets/backgrounds/${scene}.svg`; },
  card(id) { return `assets/cards/${id}.svg`; },
};

const CARD_TYPE_CN = {
  gift: '礼物', equip: '装备', mind: '攻心', relation: '攻关系', defense: '防御', tool: '工具',
};

/* Which cards need a target / secondary target, and AP cost hints.
   Used by the controller to drive the play flow. */
const CARD_RULES = {
  // mind
  '月下定情':   { target: true, secondary: true },
  '谣言中伤':   { target: true, secondary: true },
  '朱砂痣':     { target: true, secondary: true },
  '移情别恋':   { target: true },
  '流言蜚语':   { target: true },
  '抹黑':       { target: true },
  '泼脏水':     { target: true },
  '跟踪曝光':   { target: true },
  '绯闻发酵':   { target: true },
  '道德沦丧':   { target: true },
  // relation
  '夺爱':       { target: true },
  '信任崩塌':   { target: true },
  '修罗场':     { target: false },
  '胁迫':       { target: true },
  // tool
  '偷窥日记':   { target: true, secondary: true },
  '共享心事':   { target: true, secondary: true },
  '嫉妒之火':   { target: true },
  '偷衣贼':     { target: true },
  '时尚审判':   { target: true },
  '灵光乍现':   { target: false },
  '形象改造':   { target: false },
  '健身房特训': { target: false },
  '名媛课程':   { target: false },
  '突破自我':   { target: false },
  '告白书':     { confessCard: true },
  '血书':       { confessCard: true },
};

function cardRule(card) {
  return CARD_RULES[card.name] || (card.type === 'equip'
    ? { equip: true }
    : { target: card.type === 'mind' || card.type === 'relation' });
}

const CardRender = {
  /** Build a card element. source: 'hand' | 'gift' | 'equip' */
  make(card, source = 'hand') {
    const el = document.createElement('div');
    el.className = 'game-card';
    el.dataset.type = card.type;
    el.dataset.cardId = card.id;
    el.dataset.source = source;
    el.dataset.name = card.name;
    if (source === 'gift') el.classList.add('held-gift');
    if (source === 'equip') el.classList.add('equipped-card');

    const img = `<img class="gc-img" src="${Assets.card(card.id)}" alt="${card.name}"
                  onerror="this.style.visibility='hidden'">`;
    const cost = this._costLabel(card, source);
    el.innerHTML = `
      <div class="gc-type-strip"></div>
      ${cost ? `<span class="gc-cost">${cost}</span>` : ''}
      <span class="gc-badge">${CARD_TYPE_CN[card.type] || ''}</span>
      ${img}
      <div class="gc-name">${card.name}</div>`;

    el.setAttribute('draggable', 'true');
    return el;
  },

  _costLabel(card, source) {
    if (card.type === 'gift') return source === 'gift' ? '' : '';
    if (card.type === 'defense') return '';
    if (card.type === 'equip') return '';
    return '1AP';
  },

  /** Remove every card tooltip currently in the DOM (prevents orphans when the
      hand re-renders or a modal opens while a card is hovered). */
  hideAllTooltips() {
    document.querySelectorAll('.card-tip').forEach(t => t.remove());
  },

  /** Tooltip on hover */
  attachTooltip(el, card) {
    let tip = null;
    const show = (e) => {
      CardRender.hideAllTooltips();          // only ever one tip on screen
      tip = document.createElement('div');
      tip.className = 'card-tip';
      tip.style.setProperty('--cardc', getComputedStyle(el).getPropertyValue('--cardc'));
      const hold = card.hold_effect ? `<div class="ct-hold">持有：${card.hold_effect}</div>` : '';
      const eff = card.give_effect || card.effect || '';
      tip.innerHTML = `
        <div class="ct-name">${card.name}</div>
        <div class="ct-type">${CARD_TYPE_CN[card.type] || ''}</div>
        <div class="ct-effect">${eff}</div>${hold}`;
      document.body.appendChild(tip);
      move(e);
      requestAnimationFrame(() => tip.classList.add('show'));
    };
    const move = (e) => {
      if (!tip) return;
      const x = Math.min(e.clientX + 16, window.innerWidth - 250);
      const y = Math.max(e.clientY - 120, 10);
      tip.style.left = x + 'px';
      tip.style.top = y + 'px';
    };
    const hide = () => { if (tip) { tip.remove(); tip = null; } };
    el.addEventListener('mouseenter', show);
    el.addEventListener('mousemove', move);
    el.addEventListener('mouseleave', hide);
    el.addEventListener('click', hide);        // tip vanishes the moment you act on a card
    el._hideTip = hide;
  },
};
