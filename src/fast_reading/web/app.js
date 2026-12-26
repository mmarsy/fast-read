"use strict";

const $ = (id) => document.getElementById(id);
const MIN_WPM = 50, MAX_WPM = 1500, WPM_STEP = 25;
const CONTEXT_WORDS = 150;
const NEAR = 5; // words into a chapter or page where "previous" means the one before it
// After play or a jump, reading starts at this share of the speed and gets up to full speed.
const RAMP_START = 0.5, RAMP_MS = 3000;
const PLAY = "M8 5l11 7-11 7z", PAUSE = "M8 5v14M16 5v14";

// The key stays in the address after "#", which browsers don't send to the server,
// so a bookmark or home-screen icon keeps working.
const link = new URLSearchParams(location.hash.slice(1));
const key = link.get("key") || localStorage.getItem("key") || "";
if (key) localStorage.setItem("key", key);

// A speed in the link applies once; after that the phone's own setting counts.
if (Number(link.get("wpm"))) {
  localStorage.setItem("wpm", Math.max(MIN_WPM, Math.min(Number(link.get("wpm")), MAX_WPM)));
  link.delete("wpm");
  history.replaceState(null, "", "#" + link);
}

let books = [];
let book = null; // the open document, plus its id and reading times
let index = 0;
let wpm = Number(localStorage.getItem("wpm")) || 300;
let playing = false;
let beforeJump = null; // where "Back to page …" returns to
let landed = null; // where the last jump ended
let due = 0; // when the next word should appear
let ramp = 0; // milliseconds read since playing started or the last jump
let request = 0; // the latest book request; older answers are ignored
let wakeLock = null;

// --- server ---

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch("/api/" + path, { ...options, headers: { Authorization: "Bearer " + key } });
  } catch {
    throw new Error("Can't reach the computer. Check that `fastread serve` is running and that you're on the same Wi-Fi.");
  }
  if (response.status === 401) {
    throw new Error("This link isn't valid. Scan the QR code that `fastread serve` shows on the computer.");
  }
  const body = await response.json();
  if (!response.ok) throw new Error("Couldn't open this: " + body.error + ".");
  return body;
}

// --- library ---

const progressKey = (id) => "progress:" + id;

async function showLibrary() {
  request++;
  pause();
  book = null;
  $("reader").hidden = true;
  $("library").hidden = false;
  $("message").textContent = books.length ? "" : "Loading…";
  listBooks();
  try {
    books = await api("books");
    $("message").textContent = books.length ? "" : "No books yet. On the computer, run: fastread link FOLDER";
    $("open").hidden = false;
  } catch (error) {
    $("message").textContent = error.message;
  }
  listBooks();
}

function listBooks() {
  const wanted = $("search").value.trim().toLowerCase();
  $("search").hidden = books.length < 8;
  $("books").replaceChildren(...books
    .filter((b) => (b.title + " " + b.folder).toLowerCase().includes(wanted))
    .map((b) => {
      const button = document.createElement("button");
      const title = document.createElement("strong");
      const details = document.createElement("small");
      const [at, total] = JSON.parse(localStorage.getItem(progressKey(b.id)) || "[0, 1]");
      title.textContent = b.title;
      details.textContent = [b.kind.toUpperCase(), b.folder, at ? Math.ceil(100 * at / total) + "% read" : ""]
        .filter(Boolean).join(" · ");
      button.append(title, details);
      button.addEventListener("click", () => open(b.id, b.title, () => api("books/" + b.id)));
      const item = document.createElement("li");
      item.append(button);
      return item;
    }));
}

async function open(id, title, load) {
  const mine = ++request;
  $("message").textContent = `Opening ${title}…`;
  scrollTo(0, 0);
  let loaded;
  try {
    loaded = await load();
  } catch (error) {
    if (mine === request) $("message").textContent = error.message;
    return;
  }
  if (mine !== request) return;
  $("message").textContent = "";

  book = loaded;
  book.id = id;
  // Time per word, in words at the chosen speed. Longer times for long words are
  // balanced by shorter ones for the rest; pauses between sentences come on top.
  const scale = book.words.length / book.weights.reduce((sum, weight) => sum + weight, 0);
  book.times = book.weights.map((weight, i) => weight * scale + book.pauses[i]);
  book.elapsed = [0]; // before each word
  for (const time of book.times) book.elapsed.push(book.elapsed.at(-1) + time);
  const [saved] = JSON.parse(localStorage.getItem(progressKey(id)) || "[0]");
  index = Math.min(saved, book.words.length - 1);

  beforeJump = landed = null;
  book.chapterStarts = book.chapters.map((chapter) => chapter.start);
  listChapters();
  $("title").textContent = book.title;
  $("position").max = book.words.length - 1;
  $("library").hidden = true;
  $("reader").hidden = false;
  history.pushState({ reading: true }, ""); // the phone's back button closes the book
  draw();
}

// --- playback ---

const milliseconds = (words) => words * 60000 / wpm;

/** How long the current word stays on screen. */
function delay() {
  const speed = RAMP_START + (1 - RAMP_START) * Math.min(1, ramp / RAMP_MS);
  return milliseconds(book.times[index]) / speed;
}

function play() {
  if (index === book.words.length - 1) index = 0;
  playing = true;
  ramp = 0;
  due = performance.now() + delay();
  draw();
  requestAnimationFrame(tick);
  // Browsers only offer this over HTTPS or on localhost.
  navigator.wakeLock?.request("screen").then((lock) => {
    if (playing) wakeLock = lock; else lock.release();
  }, () => {});
}

function pause() {
  if (!playing) return;
  playing = false;
  wakeLock?.release();
  wakeLock = null;
  save();
  draw();
}

function tick(now) {
  if (!playing) return;
  if (now >= due) {
    if (index === book.words.length - 1) return pause();
    ramp += delay();
    index++;
    // Count from when the word was due, so late frames don't add up.
    due += delay();
    if (now > due) due = now + delay();
    if (index % 25 === 0) save();
    draw();
  }
  requestAnimationFrame(tick);
}

function seek(to) {
  index = Math.max(0, Math.min(to, book.words.length - 1));
  ramp = 0;
  due = performance.now() + delay();
  save();
  draw();
}

/** Seek further away, remembering the place so it can be returned to. */
function jump(to) {
  if (index !== landed) beforeJump = index; // several jumps in a row count as one
  landed = Math.max(0, Math.min(to, book.words.length - 1));
  seek(to);
}

function jumpBack() {
  if (beforeJump === null) return;
  const target = beforeJump;
  beforeJump = index;
  landed = target;
  seek(target);
}

/** The last of the ascending `starts` that is at or before a word; -1 if none is. */
function current(starts, word = index) {
  let low = 0, high = starts.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (starts[middle] <= word) low = middle + 1; else high = middle;
  }
  return low - 1;
}

function jumpNext(starts) {
  const next = starts[current(starts) + 1];
  if (next !== undefined && next < book.words.length) jump(next);
}

/** To the start of the current one, or of the one before when already there. */
function jumpPrevious(starts) {
  let at = current(starts);
  if (at >= 0 && index - starts[at] <= NEAR) at = current(starts, starts[at] - 1);
  jump(starts[at] ?? 0);
}

const nextChapter = () => jumpNext(book.chapterStarts);
const previousChapter = () => jumpPrevious(book.chapterStarts);
const nextPage = () => jumpNext(book.pages);
const previousPage = () => jumpPrevious(book.pages);

function previousSentence() {
  const starts = book.sentences.filter((start) => start <= index);
  // Just into a sentence, "back" means the one before; otherwise replay this one.
  const back = index - starts.at(-1) <= 2 ? 2 : 1;
  seek(starts.at(-back) ?? 0);
}

function nextSentence() {
  seek(book.sentences.find((start) => start > index) ?? book.words.length - 1);
}

function changeSpeed(step) {
  wpm = Math.max(MIN_WPM, Math.min(wpm + step, MAX_WPM));
  localStorage.setItem("wpm", wpm);
  draw();
}

function save() {
  localStorage.setItem(progressKey(book.id), JSON.stringify([index, book.words.length]));
}

// --- contents ---

const drawerOpen = () => $("contents").classList.contains("open");

function listChapters() {
  $("no-chapters").hidden = book.chapters.length > 0;
  $("chapter-jumps").hidden = !book.chapters.length;
  $("page-count").textContent = "of " + book.pages.length;
  $("page").value = "";
  $("chapters").replaceChildren(...book.chapters.map((chapter) => {
    const button = document.createElement("button");
    button.textContent = chapter.title;
    button.style.setProperty("--level", Math.min(chapter.level, 3));
    button.addEventListener("click", () => leaveContents(() => jump(chapter.start)));
    const item = document.createElement("li");
    item.append(button);
    return item;
  }));
}

function showContents() {
  pause();
  $("contents").classList.add("open");
  history.pushState({ contents: true }, ""); // the phone's back button closes the drawer
  scrollToChapter();
}

function leaveContents(action) {
  if (drawerOpen()) history.back();
  action();
}

function scrollToChapter() {
  const list = $("chapters");
  const button = list.querySelector("[aria-current]");
  if (button) list.scrollTop += button.getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientHeight / 3;
}

function drawPlace() {
  const chapter = current(book.chapterStarts);
  const page = Math.max(0, current(book.pages));
  $("chapter-title").textContent = book.chapters[chapter]?.title ?? "";
  $("chapter-label").textContent = `Chapter ${chapter + 1}/${book.chapters.length}`;
  $("page-label").textContent = `Page ${page + 1}/${book.pages.length}`;
  $("undo").hidden = beforeJump === null || beforeJump === index;
  if (beforeJump !== null) $("undo").textContent = `Back to page ${Math.max(0, current(book.pages, beforeJump)) + 1}`;

  const button = $("chapters").children[chapter]?.firstChild;
  const marked = $("chapters").querySelector("[aria-current]");
  if (button !== marked) {
    marked?.removeAttribute("aria-current");
    button?.setAttribute("aria-current", "true");
    scrollToChapter();
  }
}

// --- drawing ---

function clock(ms) {
  const seconds = Math.round(ms / 1000);
  const two = (n) => String(n).padStart(2, "0");
  const minutes = Math.floor(seconds / 60);
  return minutes < 60
    ? `${minutes}:${two(seconds % 60)}`
    : `${Math.floor(minutes / 60)}:${two(minutes % 60)}:${two(seconds % 60)}`;
}

function draw() {
  const letters = Array.from(book.words[index]);
  const focus = book.focus[index];
  $("left").textContent = letters.slice(0, focus).join("");
  $("letter").textContent = letters[focus];
  $("right").textContent = letters.slice(focus + 1).join("");
  fitWord();

  $("position").value = index;
  const left = milliseconds(book.elapsed.at(-1) - book.elapsed[index]);
  $("status").textContent = `${wpm} wpm · ${index + 1} of ${book.words.length} · ${clock(left)} left`;
  $("play").setAttribute("aria-label", playing ? "Pause" : "Play");
  $("play-icon").setAttribute("d", playing ? PAUSE : PLAY);
  drawPlace();
  drawContext();
}

/** Shrink a long word just enough to stay on the screen. */
function fitWord() {
  const pivot = $("pivot");
  pivot.style.fontSize = "";
  const space = $("word").getBoundingClientRect();
  const margin = 8;
  const letter = $("letter").getBoundingClientRect();
  const column = letter.left + letter.width / 2;
  const scale = Math.min(
    1,
    (column - space.left - margin) / (column - $("left").getBoundingClientRect().left),
    (space.right - column - margin) / ($("right").getBoundingClientRect().right - column),
  );
  if (scale < 1) pivot.style.fontSize = parseFloat(getComputedStyle(pivot).fontSize) * scale + "px";
}

function drawContext() {
  const context = $("context");
  if (playing) {
    if (context.firstChild) context.replaceChildren();
    return;
  }
  const paragraph = book.paragraphs[index];
  const nodes = [];
  let here;
  const end = Math.min(book.words.length, index + CONTEXT_WORDS);
  for (let i = Math.max(0, index - CONTEXT_WORDS); i < end; i++) {
    if (book.paragraphs[i] !== paragraph) continue;
    const span = document.createElement("span");
    span.textContent = book.words[i];
    span.dataset.index = i;
    if (i === index) {
      span.className = "current";
      here = span;
    }
    nodes.push(span, " ");
  }
  context.replaceChildren(...nodes);
  context.scrollTop = here.offsetTop - context.offsetTop - context.clientHeight / 2;
}

// --- events ---

const toggle = () => (playing ? pause() : play());

$("stage").addEventListener("click", toggle);
$("play").addEventListener("click", toggle);
$("previous").addEventListener("click", previousSentence);
$("next").addEventListener("click", nextSentence);
$("slower").addEventListener("click", () => changeSpeed(-WPM_STEP));
$("faster").addEventListener("click", () => changeSpeed(WPM_STEP));
$("position").addEventListener("input", (event) => jump(Number(event.target.value)));
$("next-chapter").addEventListener("click", nextChapter);
$("previous-chapter").addEventListener("click", previousChapter);
$("next-page").addEventListener("click", nextPage);
$("previous-page").addEventListener("click", previousPage);
$("show-contents").addEventListener("click", showContents);
$("close").addEventListener("click", () => history.back());
$("backdrop").addEventListener("click", () => history.back());
$("undo").addEventListener("click", () => leaveContents(jumpBack));
$("go").addEventListener("submit", (event) => {
  event.preventDefault();
  const start = book.pages[Number($("page").value) - 1];
  if (start === undefined) return $("page").select();
  $("page").blur(); // puts the phone's keyboard away
  $("page").value = "";
  leaveContents(() => jump(start));
});
$("context").addEventListener("click", (event) => {
  if (event.target.dataset.index) seek(Number(event.target.dataset.index));
});
$("back").addEventListener("click", () => history.back());
$("search").addEventListener("input", listBooks);
$("file").addEventListener("change", (event) => {
  const file = event.target.files[0];
  event.target.value = ""; // so the same file can be chosen again
  if (!file) return;
  open(`file:${file.name}:${file.size}`, file.name, () =>
    api("convert?name=" + encodeURIComponent(file.name), { method: "POST", body: file }));
});

addEventListener("popstate", () => {
  if (drawerOpen()) $("contents").classList.remove("open");
  else if (book) showLibrary();
});
addEventListener("resize", () => { if (book) draw(); });
document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); });
addEventListener("keydown", (event) => {
  if (!book || drawerOpen() || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.matches("input") || (event.key === " " && event.target.matches("button"))) return;
  const action = {
    " ": toggle,
    ArrowLeft: previousSentence,
    ArrowRight: nextSentence,
    ArrowUp: () => changeSpeed(WPM_STEP),
    ArrowDown: () => changeSpeed(-WPM_STEP),
    PageDown: nextPage,
    PageUp: previousPage,
    n: nextChapter,
    p: previousChapter,
    b: jumpBack,
  }[event.key];
  if (action) {
    event.preventDefault();
    action();
  }
});

showLibrary();
