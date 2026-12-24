/* The hz house comes alive: pick a room, answer at the gate. Without this file the drawing and all its words remain. */
(() => {
  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

  /* Move a group along one of the drawing's invisible ways. Where nothing may move, it is simply there. */
  function travel(group, way, ms, from = 1, to = 1) {
    const length = way.getTotalLength();
    const place = part => {
      const point = way.getPointAtLength(length * part);
      group.setAttribute('transform', `translate(${point.x} ${point.y}) scale(${from + (to - from) * part})`);
    };
    if (calm.matches || document.hidden) { place(1); return Promise.resolve(); }
    return new Promise(resolve => {
      let start = 0;
      const step = now => {
        start ||= now;
        const part = Math.min(1, (now - start) / ms);
        place(part < .5 ? 2 * part * part : 1 - (2 - 2 * part) ** 2 / 2);
        if (part < 1) requestAnimationFrame(step);
        else resolve();
      };
      requestAnimationFrame(step);
    });
  }

  /* The counter: one proposal waits, four answers, and each does what hz would do. */
  function gate(house, plan, tell) {
    const courier = plan.querySelector('.courier');
    const parked = plan.querySelector('.parked');
    const parcels = [...courier.querySelectorAll('.parcel')];
    const note = courier.querySelector('.note');
    const receipt = plan.querySelector('.slip');
    const keys = [...plan.querySelectorAll('[data-answer]')];
    const way = name => plan.querySelector(`.way-${name}`);
    let here = 0;
    let waiting = -1;
    let busy = false;
    const show = index => {
      here = index;
      parcels.forEach((parcel, at) => { parcel.style.display = at === index ? 'inline' : 'none'; });
      courier.style.opacity = '';
    };
    const hide = () => { courier.style.opacity = '0'; };
    const park = index => {
      waiting = index;
      parked.replaceChildren(...(index < 0 ? [] : [parcels[index].cloneNode(true)]));
    };
    const following = () => {
      const next = (here + 1) % parcels.length;
      return next === waiting ? (next + 1) % parcels.length : next;
    };
    /* Each answer moves the proposal and says which one comes next, and from where. */
    const moves = {
      async yes() {
        const sign = plan.querySelector(`[data-sign="${parcels[here].dataset.kind}"]`);
        house.dataset.open = '';
        await travel(courier, way(`yes${here}`), 1700, 1, .16);
        hide();
        sign.dataset.lit = '';
        receipt.style.display = 'inline';
        await pause(1100);
        delete sign.dataset.lit;
        delete house.dataset.open;
      },
      async no() {
        await travel(courier, way('no'), 900, 1, .16);
        hide();
      },
      async later() {
        const before = waiting;
        await travel(courier, way('later'), 900, 1, .5);
        park(here);
        hide();
        return before < 0 ? undefined : before;
      },
      async back() {
        note.style.display = 'inline';
        await pause(500);
        await travel(courier, way('back'), 1300, 1, .6);
        hide();
        await pause(1300);
        note.style.display = '';
        parcels[here].toggleAttribute('data-again');
        return here;
      },
    };
    const answer = async key => {
      if (busy) return;
      busy = true;
      plan.dataset.busy = '';
      keys.forEach(other => {
        other.toggleAttribute('data-on', other === key);
        other.setAttribute('aria-disabled', 'true');
      });
      tell(key.dataset.answer, plan);
      const was = waiting;
      const next = await moves[key.dataset.answer]();
      await pause(600);
      const returns = next === undefined && was >= 0 && waiting === was;
      if (returns) {
        // Not yet is not forgotten: what waited on the belt comes up again.
        park(-1);
        show(was);
        await travel(courier, way('again'), 1000, .5, 1);
      } else {
        show(next ?? following());
        await travel(courier, way('in'), 1500, .6, 1);
      }
      receipt.style.display = '';
      keys.forEach(other => { other.removeAttribute('data-on'); other.removeAttribute('aria-disabled'); });
      delete plan.dataset.busy;
      busy = false;
    };
    keys.forEach(key => {
      key.setAttribute('role', 'button');
      key.setAttribute('tabindex', '0');
      key.addEventListener('click', () => void answer(key));
      key.addEventListener('keydown', event => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        void answer(key);
      });
    });
  }

  function start(house) {
    if (house.dataset.live !== undefined) return;
    house.dataset.live = '';
    const said = house.querySelector('.hz-house-said');
    const lines = house.querySelector('template').content;
    const rooms = [...house.querySelectorAll('[data-room]')];
    const words = [...house.querySelectorAll('[data-words]')];
    const choose = (key, quiet) => {
      rooms.forEach(room => {
        if (room.dataset.room === key && !quiet) room.setAttribute('aria-current', 'true');
        else room.removeAttribute('aria-current');
      });
      words.forEach(word => word.toggleAttribute('data-shown', word.dataset.words === key));
      said.textContent = '';
    };
    /* A picked room must not lie under the card that has just come up. */
    const clear = target => {
      house.dataset.picked = '';
      const card = house.querySelector('.hz-house-words');
      const place = target.getBoundingClientRect();
      // Its height, not its place: it is still on its way up.
      const over = place.bottom - (innerHeight - card.offsetHeight - 20);
      if (place.right < card.getBoundingClientRect().left || over <= 0) return;
      const room = Math.max(0, place.top - 72);
      scrollBy({ top: Math.min(over, room), behavior: calm.matches ? 'auto' : 'smooth' });
    };
    const tell = (answer, plan) => {
      choose('gate');
      said.textContent = lines.querySelector(`[data-said="${answer}"]`).textContent;
      clear(plan.querySelector('[data-room="gate"]'));
    };
    rooms.forEach(room => room.addEventListener('click', event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey) return;
      event.preventDefault();
      choose(room.dataset.room);
      clear(room);
    }));
    house.querySelectorAll('.hz-plan').forEach(plan => gate(house, plan, tell));
    const asked = words.find(word => `#${word.id}` === location.hash);
    choose(asked ? asked.dataset.words : 'gate', !asked);
    // Nothing moves while nobody can see it.
    new IntersectionObserver(([entry]) => house.toggleAttribute('data-still', !entry.isIntersecting)).observe(house);
  }
  const begin = () => document.querySelectorAll('[data-house]').forEach(start);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', begin);
  else begin();
})();
