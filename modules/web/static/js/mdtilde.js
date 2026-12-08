// Strikethrough only in the double form ~~text~~. GFM in marked also strikes through a pair of single tildes, but a lone
// "~" is how people write "about" (~6 000 photos, ~$2): two of them in a paragraph crossed out everything between them.
// An extension for marked.use(): a "~" that is not followed by another "~" is not a strikethrough opener — it stays a
// plain character (marked's text rule takes it); "~~" goes on to marked's own rule. No imports: a test loads it without
// a page.
export const onlyDoubleTilde = {
  tokenizer: {
    del(src) {
      return /^~(?!~)/.test(src) ? undefined : false;   // false — marked's own rule
    },
  },
};
