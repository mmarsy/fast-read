"use strict";

const $ = (id) => document.getElementById(id);
const MIN_WPM = 50, MAX_WPM = 1500, WPM_STEP = 25;
const CONTEXT_WORDS = 150;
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
let book = null; // the open document, plus its id and elapsed weights
let index = 0;
let wpm = Number(localStorage.getItem("wpm")) || 300;
let playing = false;
let due = 0; // when the next word should appear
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
  book.elapsed = [0]; // elapsed[i] is the total weight of the words before i
  for (const weight of book.weights) book.elapsed.push(book.elapsed.at(-1) + weight);
  const [saved] = JSON.parse(localStorage.getItem(progressKey(id)) || "[0]");
  index = Math.min(saved, book.words.length - 1);

  $("title").textContent = book.title;
  $("position").max = book.words.length - 1;
  $("library").hidden = true;
  $("reader").hidden = false;
  history.pushState({ reading: true }, ""); // the phone's back button closes the book
  draw();
}

// --- playback ---

// Scaled so the pauses don't make the text slower than the chosen speed overall.
const milliseconds = (weight) => weight * book.words.length / book.elapsed.at(-1) * 60000 / wpm;

function play() {
  if (index === book.words.length - 1) index = 0;
  playing = true;
  due = performance.now() + milliseconds(book.weights[index]);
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
    index++;
    // Count from when the word was due, so late frames don't add up.
    due += milliseconds(book.weights[index]);
    if (now > due) due = now + milliseconds(book.weights[index]);
    if (index % 25 === 0) save();
    draw();
  }
  requestAnimationFrame(tick);
}

function seek(to) {
  index = Math.max(0, Math.min(to, book.words.length - 1));
  due = performance.now() + milliseconds(book.weights[index]);
  save();
  draw();
}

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
  let current;
  const end = Math.min(book.words.length, index + CONTEXT_WORDS);
  for (let i = Math.max(0, index - CONTEXT_WORDS); i < end; i++) {
    if (book.paragraphs[i] !== paragraph) continue;
    const span = document.createElement("span");
    span.textContent = book.words[i];
    span.dataset.index = i;
    if (i === index) {
      span.className = "current";
      current = span;
    }
    nodes.push(span, " ");
  }
  context.replaceChildren(...nodes);
  context.scrollTop = current.offsetTop - context.offsetTop - context.clientHeight / 2;
}

// --- events ---

const toggle = () => (playing ? pause() : play());

$("stage").addEventListener("click", toggle);
$("play").addEventListener("click", toggle);
$("previous").addEventListener("click", previousSentence);
$("next").addEventListener("click", nextSentence);
$("slower").addEventListener("click", () => changeSpeed(-WPM_STEP));
$("faster").addEventListener("click", () => changeSpeed(WPM_STEP));
$("position").addEventListener("input", (event) => seek(Number(event.target.value)));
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

addEventListener("popstate", () => { if (book) showLibrary(); });
addEventListener("resize", () => { if (book) draw(); });
document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); });
addEventListener("keydown", (event) => {
  if (!book || event.target.matches("button, input")) return;
  const action = {
    " ": toggle,
    ArrowLeft: previousSentence,
    ArrowRight: nextSentence,
    ArrowUp: () => changeSpeed(WPM_STEP),
    ArrowDown: () => changeSpeed(-WPM_STEP),
  }[event.key];
  if (action) {
    event.preventDefault();
    action();
  }
});

showLibrary();
