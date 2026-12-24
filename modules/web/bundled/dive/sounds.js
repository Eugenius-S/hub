// Which name was said: the words heard against the names on the page, by sound. The recognizer writes "dmg2" as it hears it
// ("Demo Day 2", "DMG two", in the letters of another alphabet, spelled), so names are compared by a rough key of their sound,
// not by their letters. No DOM here. The words for letters and numbers of the page's language: web.dive.say_letters, _numbers.
const EN = { letters: "ay=a|bee=b|cee,see=c|dee=d|ee=e|ef=f|gee=g|aitch=h|eye=i|jay=j|kay=k|el=l|em=m|en=n|oh=o|pee=p|cue=q|ar=r|ess=s|tee=t|vee=v|ex=x|zee,zed=z",
  numbers: "zero=0|one=1|two,too=2|three=3|four=4|five=5|six=6|seven=7|eight=8|nine=9|ten=10" };
// the Cyrillic letters from U+0430 on, as one reads them; capitals are single sounds: S sh, C ch, Z zh, J dj
const CYR = "a b v g d e Z z i i k l m n o p r s t u f h s C S S - i - e iu ia".split(" ");
const MORE = { 0x451: "e", 0x454: "e", 0x456: "i", 0x457: "i", 0x491: "g" };
// how a letter is read aloud: the English way and the way of the languages that say "de, em, ge"
const READ = [{ b: "bi", c: "si", d: "di", f: "ef", g: "Ji", h: "eiC", j: "Jei", k: "kei", l: "el", m: "em", n: "en", p: "pi", q: "kiu", r: "ar", s: "es", t: "ti", v: "vi", w: "dablu", x: "eks", y: "uai", z: "zed" },
  { b: "be", c: "se", d: "de", f: "ef", g: "ge", h: "ha", j: "iot", k: "ka", l: "el", m: "em", n: "en", p: "pe", q: "ku", r: "er", s: "es", t: "te", v: "ve", w: "ve", x: "iks", y: "igrek", z: "zet" }];
// a word written in Latin letters: "mail" is "mel", the silent e makes "dive" "daiv" and "base" "bes", but "service" stays "servis".
// Not for a word of another alphabet: its last e is said
const WRITTEN = [[/c(?=[eiy])/g, "s"], [/ai(?=[^aeiou\d])/g, "e"], [/(?<=[aeiouy].*)(ise|(?<=[hst])ive|(?<!l)ine)$/, (e) => e.slice(0, 2)], [/(?<![aeiou])i([^aeiouy\d])e$/, "ai$1"], [/(?<![aeiou])a([^aeiouy\d])e$/, "e$1"]];
const RULES = [[/sch|sh/g, "S"], [/ch/g, "C"], [/zh/g, "Z"], [/dZ|dj|j/g, "J"], [/ck/g, "k"], [/ph/g, "f"], [/th/g, "t"], [/kh/g, "h"], [/qu/g, "kv"], [/x/g, "ks"], [/w/g, "v"],
  [/c(?=[eiy])/g, "s"], [/[cq]/g, "k"], [/oo/g, "u"], [/ee|ea/g, "i"], [/ou|ow|aw/g, "au"], [/ay/g, "e"], [/y/g, "i"], [/ei/g, "e"], [/(?<=[^aeiou\d]{1}.*[^aeiou\d])e$/g, ""], [/(.)\1+/g, "$1"]];

export const plain = (text) => text.toLowerCase().replaceAll("\u0451", "\u0435").replace(/[^\p{L}\p{M}\p{N}\s]/gu, " ").replace(/\s+/g, " ").trim();
const latin = (word) => [...word].map((c) => { const n = c.codePointAt(0); return n >= 0x430 && n < 0x450 ? CYR[n - 0x430].replace("-", "") : MORE[n] ?? c; }).join("");
const by = (rules, word) => rules.reduce((s, [a, b]) => s.replace(a, b), word);
function sound(word) {
  const bare = word.normalize("NFD").replace(/[\u0300-\u0305\u0307\u0309-\u036f]/g, "").normalize("NFC");
  return by(RULES, /^[a-z]+$/.test(bare) ? by(WRITTEN, bare) : latin(bare));
}

const SURE = 0.85, FAR = 0.6, NEAR = 0.6;   // talk that names nothing here stays under 0.5
const VOWEL = /[aeiou]/, ALIKE = ["bp", "dt", "gkh", "Jg", "Jd", "JZ", "zs", "ZS", "Cs", "CS", "vf", "mn", "zS"];
const weight = (c) => (/\d/.test(c) ? 1.5 : VOWEL.test(c) ? 0.4 : 1);
const weigh = (score, idle) => (idle && score < SURE ? score * 0.85 : score);
const known = {};
const swap = (a, b) => (known[a + b] ??= a === b ? 0 : VOWEL.test(a) && VOWEL.test(b) ? 0.3 : /\d/.test(a + b) ? 1.8 : ALIKE.some((p) => p.includes(a) && p.includes(b)) ? 0.4 : 1.2);
const totals = new Map();
function total(s) {
  let n = totals.get(s);
  if (n === undefined) { n = 0; for (const c of s) n += weight(c); if (totals.size > 20_000) totals.clear(); totals.set(s, n); }
  return n;
}
// 1 — the same sound, 0 — nothing in common
export function alike(a, b, least = NEAR) {
  if (a === b) return a ? 1 : 0;
  const A = total(a), B = total(b);
  if (Math.min(A, B) < least * Math.max(A, B)) return 0;   // too short or too long to be near: hundreds of names are looked through
  const W = Array.from(b, weight), most = (1 - least) * Math.max(A, B);
  let row = [0];
  for (const w of W) row.push(row.at(-1) + w);
  for (const x of a) {
    const out = weight(x), next = [row[0] + out];
    let least = next[0];
    for (let j = 0; j < W.length; j++) {
      const v = Math.min(row[j] + swap(x, b[j]), row[j + 1] + out, next[j] + W[j]);
      next.push(v);
      if (v < least) least = v;
    }
    if (least > most) return 0;
    row = next;
  }
  return Math.max(0, 1 - row.at(-1) / Math.max(A, B, 1));
}

const SPELLED = (w) => /^[b-df-hj-np-tv-xz]{2,5}$/.test(w);   // no vowel: read by letters
const table = (...lists) => new Map(lists.join("|").split("|").flatMap((x) => { const [said, is] = x.split("="); return is ? said.split(",").map((w) => [plain(w), is.trim()]) : []; }));

export function createSounds(t) {
  const letters = table(EN.letters, t("web.dive.say_letters")), numbers = table(EN.numbers, t("web.dive.say_numbers"));
  const split = (text) => plain(text).replace(/(\d+)/g, " $1 ").trim().split(/\s+/).filter(Boolean);
  const cache = new Map();
  // the keys of what was heard: as words, and with the letters said one by one put together ("de em ge two" → "dmg2")
  function heard(text) {
    const words = split(text).map((w) => numbers.get(w) || w), whole = words.map(sound).join("");
    const one = (w) => letters.get(w) || (/^[a-z]$/.test(w) ? w : "");
    let run = "", spelled = "", some = false;
    const flush = () => { if (run.length > 1) some = true; spelled += run; run = ""; };
    for (const w of words) { const c = one(w); if (c) run += c; else { flush(); spelled += /\d/.test(w) ? w : sound(w); } }
    flush();
    return some ? [whole, spelled.replace(/(.)\1+/g, "$1")] : [whole];
  }
  // the keys of a name: the whole of it and its last parts ("dmg2" of "shop-site-dmg2"); what has no vowel is read by letters
  function keys(name) {
    const got = cache.get(name);
    if (got) return got;
    const parts = split(name), out = new Map(), put = (k, w) => { if (k && !(out.get(k) >= w)) out.set(k, w); };
    // an identifier is called by any run of its parts, a title in plain words — as it is
    const runs = /\s/.test(name.trim()) || parts.length < 2 ? [[parts, 1]]
      : parts.flatMap((_, i) => parts.slice(i).map((_, n) => [parts.slice(i, i + n + 1), n + 1 === parts.length ? 1 : i + n + 1 === parts.length ? 0.98 : 0.94]));
    for (const [run, worth] of runs) {
      if (/^\d+$/.test(run.join(""))) continue;   // a number alone is nobody's name
      put(run.map(sound).join(""), worth);
      if (run.some(SPELLED)) for (const read of READ) put(run.map((w) => (SPELLED(w) ? [...w].map((c) => read[c] || c).join("") : sound(w))).join(""), worth);
    }
    const list = [...out];
    if (cache.size > 3000) cache.clear();
    cache.set(name, list);
    return list;
  }
  return {
    // items: [{ id, names, idle? }] → [{ id, score, rate }], the best first; idle — a name nobody has used for long: of two about
    // as near it comes second, said exactly it is as good as any. rate is for that order only: how near it is, score tells
    rank(text, items, least = NEAR) {
      const said = heard(text);
      if (!said[0]) return [];
      const count = new Map();
      for (const it of items) for (const k of new Set(it.names.flatMap((n) => keys(n).map(([k]) => k)))) count.set(k, (count.get(k) || 0) + 1);
      const near = ([k, w]) => {
        const like = Math.max(...said.map((h) => alike(h, k, least)));
        return w < 1 && count.get(k) > 2 && like < SURE ? 0 : like * w;   // a part of many names ("dev") is nobody's: only when said as it is
      };
      return items.map(({ id, names, idle }) => {
        const score = Math.max(0, ...names.flatMap((n) => keys(n).map(near)));
        return { id, name: plain(names[0]), parts: split(names[0]).length, score, rate: weigh(score, idle) };
      }).sort((a, b) => b.rate - a.rate);
    },
    // long enough to be told from any other word by its sound alone ("door" is not)
    long: (text) => total(heard(text)[0]) >= 4.5,
    // one of the names was clearly said → { id }, two or three are about as near → { ids }, nothing near → null
    // `longer` — another name goes on where this one ends ("shop-site", "shop-site-dmg2"): the words may not be over
    pick(text, items) {
      const [first, ...rest] = this.rank(text, items);
      if (!first || first.score < NEAR) return null;
      const goes = (x) => x.parts > first.parts && x.name.startsWith(first.name);
      const next = rest[0]?.rate || 0, ahead = first.rate - next;
      if (first.score === 1 && next < 1 || first.score >= SURE && ahead >= 0.05 || first.score >= FAR && ahead >= 0.2) return { id: first.id, score: first.score, longer: rest.some(goes) };
      const close = [first, ...rest].filter((x) => x.score >= NEAR && x.rate >= first.rate - 0.15).slice(0, 3);
      return { ids: close.map((x) => x.id), score: first.score };
    },
  };
}
