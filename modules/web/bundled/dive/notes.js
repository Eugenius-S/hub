// Remarks said aloud (spec d4041261): which phrase is a remark, which one asks for a picture, and the list they gather in.
// No DOM here. The words themselves are in the catalogs (web.dive.shot_say_*, a comma between them): the hub's language is
// the person's; the English ones always work next to them.
const EN = { note: "note, remark, comment", before: "and, so, one more, another, next, new", more: "also, next, one more, and",
  shot: "snap, snapshot, screenshot, take a picture, take a snapshot, take a screenshot", not: "not, don't, no, without", all: "that's all, this is all, all this, all of this, all that" };

const W = "[\\p{L}\\p{N}]", GAP = "[\\s:,.;!\\u2013\\u2014-]*";
const any = (words) => [...new Set(words.toLowerCase().split(",").map((w) => w.trim()).filter(Boolean))].sort((a, b) => b.length - a.length)
  .map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
const CLAUSE = /[,.;:!?\u2013\u2014\n]+/u;
const cap = (s) => s.charAt(0).toLocaleUpperCase() + s.slice(1);
const words = (s) => s.trim().split(/\s+/).filter(Boolean);

// say(name) → the catalog's words for note | before | more | shot | not | all
export function createReader(say) {
  const w = Object.fromEntries(Object.keys(EN).map((k) => [k, any(`${say(k)}, ${EN[k]}`)]));
  const start = `^[^\\p{L}\\p{N}]*`, whole = (x) => `(?<!${W})(?:${x})(?!${W})`;
  const rx = {
    note: new RegExp(`${start}(?:(?:${w.before})[\\s,]+){0,3}(?:${w.note})(?!${W})${GAP}`, "iu"),
    more: new RegExp(`${start}(?:${w.more})(?!${W})(${GAP})`, "iu"),
    all: new RegExp(`${start}(?:${w.all})(?!${W})${GAP}(.*?)[\\s.!]*$`, "isu"),
    shot: new RegExp(whole(w.shot), "giu"), not: new RegExp(whole(w.not), "iu"), nots: new RegExp(whole(w.not), "giu"), only: new RegExp(`^(?:${w.shot})$`, "iu"),
  };
  // a picture is asked for: the word is there, and no "not" stands right by it in the same clause
  function asked(clause) {
    for (const m of clause.matchAll(rx.shot)) {
      const near = [...words(clause.slice(0, m.index)).slice(-2), ...words(clause.slice(m.index + m[0].length)).slice(0, 1)].join(" ");
      if (!rx.not.test(near)) return true;
    }
    return false;
  }
  const shot = (text) => text.split(CLAUSE).some(asked);
  // the remark without the request itself: a clause at either end with nothing else in it (", snap", ", don't snap")
  function bare(text) {
    const short = (c) => c.search(rx.shot) >= 0 && !c.replace(rx.shot, " ").replace(rx.nots, " ").trim();
    let s = text.trim().replace(/[\s,;:]+$/u, "");
    const tail = s.replace(/[.!?\s]+$/u, "").split(CLAUSE);
    if (tail.length > 1 && short(tail.at(-1))) s = s.slice(0, s.lastIndexOf(tail.at(-1))).replace(/[\s,;:\u2013\u2014-]+$/u, "");
    const head = s.split(CLAUSE);
    if (head.length > 1 && short(head[0])) s = s.slice(head[0].length).replace(/^[\s,.;:!\u2013\u2014-]+/u, "");
    return rx.only.test(s.replace(/[.!?\s]+$/u, "")) ? "" : cap(s);
  }
  // a remark's own words: without "remark:" and "also:" in front and without the request for a picture
  // "next" with nothing after it but the words themselves is one of them: "remark: next button does nothing"
  // while in "one more snapshot" there are no words of a remark at all
  function clean(text) {
    const own = text.replace(rx.note, ""), rest = own.replace(rx.more, "");
    if (rest.trim() && !bare(rest)) return "";
    return bare(own.replace(rx.more, (all, gap) => (/[:,.\u2013\u2014-]/u.test(gap) ? "" : all)));
  }

  return {
    clean, shot,
    // → { kind: "start" } | { kind: "note", text, shot } | { kind: "shot", shot } | { kind: "collect", to } | null (not a remark)
    // open — the list is begun; live — a window for the pictures is chosen
    read(text, { open = false, live = false } = {}) {
      const wants = shot(text), said = rx.note.test(text), more = open && text.match(rx.more);
      if (said || (open && wants) || (more && /[:,.\u2013\u2014-]/u.test(more[1]))) {
        const own = clean(text);
        if (own) return { kind: "note", text: own, shot: wants };
        return wants ? { kind: "shot", shot: true } : said ? { kind: "start" } : null;
      }
      if (live && wants && words(text).length <= 3) return { kind: "shot", shot: true };
      const all = open && text.match(rx.all);
      return all ? { kind: "collect", to: all[1].trim() } : null;
    },
  };
}

// The list: remarks in the order they were said, each with its own pictures
export function createBook() {
  let items = [], open = false;
  const book = {
    get open() { return open; },
    get items() { return items; },
    get size() { return items.length; },
    get pictures() { return items.reduce((n, x) => n + x.pictures.length, 0); },
    begin() { open = true; },
    add(text, picture) {
      open = true;
      const item = { text, pictures: picture ? [picture] : [] };
      items.push(item);
      return item;
    },
    drop(item) { items = items.filter((x) => x !== item); },
    // the whole list goes into a field; back — it did not get there, or was taken back
    take() { const all = items; items = []; open = false; return all; },
    back(all) { items = [...all, ...items]; open = true; },
  };
  return book;
}

// one remark stands as it is, several are numbered
export const lead = (i, all) => (i ? "\n" : "") + (all.length > 1 ? `${i + 1}. ` : "") + all[i].text;
