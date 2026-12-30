// How times, sizes and names read, and what a film is doing in one line. No drawing here.

export const plural = (n, one, many) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many || one + "s"}`;
const two = (n) => String(n).padStart(2, "0");

/// How long something takes: 48s, 6m 05s, 1h 12m.
export function duration(s) {
  const t = Math.max(0, Math.round(s || 0));
  if (t < 60) return `${t}s`;
  if (t < 3600) return `${Math.floor(t / 60)}m ${two(t % 60)}s`;
  return `${Math.floor(t / 3600)}h ${two(Math.floor(t / 60) % 60)}m`;
}

/// A place in a film, as a player shows it.
export function clock(s) {
  const t = Math.max(0, Math.round(s || 0));
  return t >= 3600 ? `${Math.floor(t / 3600)}:${two(Math.floor(t / 60) % 60)}:${two(t % 60)}` : `${Math.floor(t / 60)}:${two(t % 60)}`;
}

/// A film's length as a title page gives it: 1 hr 40 min.
export function runtime(s) {
  const m = Math.max(1, Math.round(s / 60));
  if (m < 60) return `${m} min`;
  return m % 60 ? `${Math.floor(m / 60)} hr ${m % 60} min` : `${m / 60} hr`;
}

export function size(b) {
  if (!(b > 0)) return "";
  return b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.round(b / 1e6)} MB`;
}

/// How far a step is, in its own unit.
export function amount(done, total, unit) {
  if (unit === "bytes") {
    return total >= 1e9 ? `${(done / 1e9).toFixed(1)} of ${(total / 1e9).toFixed(1)} GB` : `${Math.round(done / 1e6)} of ${Math.round(total / 1e6)} MB`;
  }
  const n = (x) => Math.floor(x).toLocaleString("en-US");
  return `${n(done)} of ${n(total)}${unit ? " " + unit : ""}`;
}

export const timeOfDay = (epoch) => (epoch ? new Date(epoch * 1000).toLocaleTimeString("en-GB") : "");

/// The engine's reasons are written to follow a colon; on the page they stand alone.
export function sentence(s) {
  if (!s) return "";
  return s[0].toUpperCase() + s.slice(1) + (/[.!?]$/.test(s) ? "" : ".");
}

/// A swear word where it is listed: one star for its vowel (decided 2026-12-28, since 2026-12-30 with one star only: starred.py).
/// A slur keeps its ends only. Only how it reads: a switch is still known by its key.
const SWEAR = /\b(god)?(?:(fuck|shit|bitch|damn|hell|ass|piss|crap|prick|dick)|(nigger|negro))\b/gi;
export const starred = (s) => s.replace(SWEAR, (_all, god, w, slur) => (god || "") + (slur ? slur[0] + "*".repeat(slur.length - 2) + slur.at(-1) : w.replace(/^([aeiou]|.[^aeiou]*)./i, "$1*")));
/// A filtered file's name lists its custom filters in its tag. The film's own title stays its own.
export const starredTag = (name) => name.replace(/\{edition-[^}]*\}/, starred);

/// As a name is typed to find it: "miserables" finds "Les Misérables", and curly apostrophes are straight ones.
export const typed = (s) => (s || "").normalize("NFD").replace(/\p{M}/gu, "").replace(/[\u2018\u2019]/g, "'").toLowerCase().trim();

// ---- films ----

export const filmKey = (f) => f.remote_path || f.fingerprint || f.source_name || "";

/// The film's name without its file's particulars.
export function shortTitle(f) {
  let t = f.title || f.source_name || "unknown";
  const b = t.indexOf(" [");
  t = b > 0 ? t.slice(0, b) : t.replace(/\.[A-Za-z0-9]{1,4}$/, "");      // the extension goes with the tags
  return t.replace(/ *\{edition-([^}]*)\}/, ", $1");
}

/// checking: VidAngel is being asked. unavailable: it has no filters for the title. ready: Activate is
/// the next thing. queued: activated, and its turn is to come. stopping: deactivated, and its work is on its
/// way out. The rest say themselves.
export function phaseOf(f, current) {
  const p = f.pipeline;
  if (f.state === "failed" || (p && p.error && !current)) return "failed";
  if (current) return !f.active ? "stopping" : p && p.waiting ? "waiting" : "working";
  if (f.state === "done") return "done";
  if (!f.plan) {
    if (f.decide === "checking") return "checking";
    if (f.unavailable === true || f.decide === "none") return "unavailable";
    return "ready";
  }
  return f.active ? "queued" : "ready";
}

export const GLYPH = { waiting: "wait", stopping: "wait", failed: "fault", checking: "search", unavailable: "none", ready: "ready", queued: "line", done: "done" };

/// {said, detail}: what went wrong in plain words, and the engine's own reading under it. A refused
/// edition's reading is four lines of numbers; the one thing that matters comes first.
export function failure(message) {
  const m = (message || "").replaceAll("Activate to try again.", "").trim();
  if (!m) return { said: "It failed.", detail: null };
  const lead = "output rejected:";
  if (!m.startsWith(lead)) return { said: sentence(m), detail: null };
  return { said: "The edition was made, but it did not pass its checks and was not uploaded.", detail: m.slice(lead.length).trim() || null };
}

/// {said, file} of a finished film, from the engine's own note. The level is read off the file: the
/// row's can have been moved since, for another edition.
export function made(detail) {
  const said = "The filtered edition is written.";
  if (!(detail || "").startsWith("rendered ")) return { said, file: null };
  const file = detail.slice(9).trim();
  const level = ["PG-13", "PG", "G"].find((l) => file.includes(`{edition-Filtered ${l}}`) || file.includes(`{edition-Filtered ${l} `) || file.includes(`{edition-Filtered ${l},`));
  return { said: level ? `The ${level} edition is written.` : said, file: file || null };
}

/// A finished film's line in the list: every level it was made at (the row's `editions`).
export function madeAt(levels) {
  const l = levels || [];
  return l.length ? `Filtered at ${l.length > 1 ? `${l.slice(0, -1).join(", ")} and ${l[l.length - 1]}` : l[0]}` : "Filtered edition written";
}

/// What each level starts the switches at (plan.starts). Read off engine/lexicon.TIERS, engine/levels.py, plan.SETTINGS
/// and plan.SCENES_OFF_BY_DEFAULT / ROWS_OFF_BY_DEFAULT: move one and move the other.
export const LEVELS = ["G", "PG", "PG-13"];
export const LEVEL_SAYS = {
  "G": "Every listed word is muted, and every marked scene is a black screen, kisses included. Violence that is only heard or talked about stays where it is no more than a threat, a gunshot or a fall.",
  "PG": "Mutes slurs, God, Jesus, godd*mn, sexual words, b*tch, sh*t and stronger; d*mn, h*ll, a*s, p*ss and cr*p stay. Every marked scene is a black screen except a kiss described as nothing more and, with Selective AI Censoring on, the violence, drugs, medical, nudity and sex scenes that are mild enough for PG. Violence that is only heard or talked about stays, and so does other marked talk unless it is crude or tells how somebody took their own life.",
  "PG-13": "Mutes slurs, Jesus, Christ, godd*mn, f*ck and the strong sexual words; God, d*mn, sh*t, b*tch, a*s, p*ss, cr*p and h*ll stay. Gore is a black screen, and so are nudity, sex, graphic violence, drugs and medical scenes, except, with Selective AI Censoring on, those that are mild enough for PG-13; non-graphic violence, immodesty and kissing stay where nothing worse is described.",
};

/// One line for each setting under the level (plan.SETTINGS): what stands under it.
export const SETTING_SAYS = {
  strong: "Sh*t, b*tch, b*stard and the like.",
  mild: "D*mn, h*ll, a*s, p*ss, cr*p and the like.",
  god: "God, where it is not a prayer or a blessing.",
  childish: "Name-calling and the like: stupid, butt, geez.",
  kissing: "A kiss that is described as nothing more.",
  clothes: "Cleavage, underwear and the like, with nobody naked.",
  nudity: "Baths, undressing and naked bodies.",
  sex: "Couples in bed, and sex.",
  suggestive: "Suggestive looks, touches, dances and signs.",
  violence: "Fights, threats and shootings with little or no blood.",
  graphic: "Fights, stabbings and shootings with blood or wounds.",
  gore: "Open wounds, severed parts and mangled bodies.",
  drugs: "Drinking, smoking and drugs.",
  medical: "Needles, operations, births, vomiting.",
  marked: "Scenes that are marked under no heading.",
  heard_violence: "Threats to kill, and killings somebody speaks of.",
  crude_talk: "Crude remarks without a swear word.",
  talk: "Suicide, drugs and the like, only spoken of.",
};
export const sillySays = (on) => `A muted swear word becomes ${on ? "a silly one instead of a plain one" : "a plain one instead of a silly one"}.`;

/// What stands beside a scene the rating decides on, until the film is processed, and beside one he decided himself.
export const LATER = "Decided during processing";
export const BY_HAND = "Set by hand";
/// One no switch moves (plan.locked).
export const LOCKED = "Always censored";

/// A gunshot behind a black screen (plan.no_shots). Sounds to choose from, not on and off: "Gunshots, on" would say that
/// they are heard.
export const shotsAt = (level) => [[true, "Another sound"], ["trust", byRating(level)], [false, "Soft"]];
/// The rating's own position is the soft shot everywhere until the sound is chosen scene by scene (plan.no_shots): then it gets a sentence of its own.
export const shotsSay = (is) => (is === true ? "Behind a black screen, a gunshot becomes another sound that fits what happens." : "Behind a black screen, a gunshot stays one, soft and far off.");

/// How plainly a black screen says what happened (plan.wording): the same moment three times.
export const WORDINGS = [["G", "Gentle", "A man hurts another man."], ["PG", "Plain", "A man stabs another man."], ["PG-13", "Exact", "A man stabs another man in the chest."]];

export const EVERY_LEVEL = "Censored at every level: slurs, Jesus, Christ, godd*mn, f*ck and the strong sexual words; naked bodies and sex.";
export const modeSays = (level) => `Where a switch stands on ${byRating(level).replace("-", "-\u2060")}, LocalAngel weighs each one for that rating and censors what is too much for it, and what it is not sure of. Violence, gore, drugs, medical, nudity and sex scenes are decided while the film is processed; until then their numbers are an estimate.`;

/// The positions of a filter's switch are called by what happens to the thing (decided 2026-12-30): left in, it is seen or
/// heard, and the one where the rating decides is "Censored" with the rating's name. In the code they stay false, "trust" and true.
export const leftIn = (heard) => (heard ? "Heard" : "Shown");
export const sides = (heard) => [[false, leftIn(heard)], [true, "Censored"]];
export const positions = (heard, level) => [[false, leftIn(heard)], ["trust", byRating(level)], [true, "Censored"]];
/// The toggle beside the levels, which puts the switches there that start there.
export const selective = (level) => `Selective AI Censoring - ${level}`;
export const byRating = (level) => `Censored ${level}`;
export function censored(x, level) {
  const n = `${x.about ? "about " : ""}${x.on.toLocaleString("en-US")} of ${x.all.toLocaleString("en-US")}`;
  return level ? `${byRating(level)}: ${n}` : `${n} censored`;
}
export const SILLY = [[false, "Plain"], [true, "Silly"]];
