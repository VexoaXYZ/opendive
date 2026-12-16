"""fastcu.memory (the owner's memory file) and fastcu.skills (the rules that read it): "remember that ...",
"open my browser", "go to gmail", "write a draft to sam"; in the policy, the hands, the session and the
interface, on the simulated Mac. Every address here is made up."""
import os
import stat

import pytest

from fastcu import fastpath as F
from fastcu import memory as M
from fastcu import skills as SK
from fastcu.live import hands as H
from fastcu.live import trace as TR
from fastcu.live.macos import MacOps
from fastcu.live.policy_whenbig import WhenbigPolicy, load_settings
from fastcu.live.screen import Capturer
from fastcu.live.session import Session
from fastcu.live.speech import LineSource
from fastcu.mac import ax
from fastcu.schema import Candidate, Context, NOT_YET

from test_live_hands import cand, finder_menubar, finder_window, hands, screen  # noqa: F401
from test_live_session import Model
from fake_macos import World

WEB = "route:web.open"
SAM = "sam@example.com"


@pytest.fixture(autouse=True)
def rules_off_afterwards():
    yield
    SK.use(None)


@pytest.fixture
def mem(tmp_path):
    m = M.Memory(str(tmp_path / "cfg" / "memory.toml"))
    assert m.remember("remember that Sam's email is sam@example.com").ok
    SK.use(m, "Aside")
    return m


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = World()
    w.add_app("Finder", "com.apple.finder", 400, finder_menubar(), finder_window(), front=True,
              focused={"role": "AXTextField", "description": "Search", "value": ""})
    w.launchable["Aside"] = ("com.aside.browser", 800, None, None)
    w.install(monkeypatch)
    apps = []
    for name, bid in (("Aside", "com.aside.browser"), ("Google Chrome", "com.google.Chrome")):
        d = tmp_path / f"{name}.app"
        d.mkdir()
        apps.append({"name": name, "path": str(d), "root": str(tmp_path), "bundle_id": bid})
    w.installed = apps
    return w


# ---------------------------------------------------------------- the memory file

def test_remember_understands_emails_apps_and_sites_and_says_what_it_did(tmp_path):
    m = M.Memory(str(tmp_path / "memory.toml"))
    n = m.remember("remember that Sam's email is sam@example.com")
    assert (n.ok, n.text, n.sub) == (True, "I’ll remember Sam’s email", SAM)
    assert m.remember("Remember Sam Lee email address is sam dot lee at example dot org.").ok
    assert m.remember("the email for jo is jo_b at example dot com").ok
    assert m.remember("remember that my email is me@example.com").text == "I’ll remember your email"
    assert m.remember("remember my browser is chrome").text == "I’ll use Chrome as your browser"
    assert m.remember("remember that my music app is the Spotify app").ok
    n = m.remember("remember that the dashboard is at vercel dot com slash dashboard")
    assert (n.text, n.sub) == ("I’ll remember Dashboard", "vercel.com/dashboard")
    assert m.people == {"sam": SAM, "sam lee": "sam.lee@example.org", "jo": "jo_b@example.com", "me": "me@example.com"}
    assert m.apps == {"browser": "chrome", "music app": "Spotify"}
    assert m.sites == {"dashboard": "https://vercel.com/dashboard"}
    for bad, says in (("remember to buy milk", "I can remember emails, apps and sites"),
                      ("remember sam's email is banana", "That does not read as an email address")):
        n = m.remember(bad)
        assert not n.ok and n.text == says
    assert m.people["sam"] == SAM                                  # a bad sentence changes nothing


def test_the_file_is_plain_private_and_read_back(tmp_path):
    path = str(tmp_path / "deep" / "memory.toml")
    m = M.Memory(path)
    m.remember("remember that Sam's email is sam@example.com")
    m.remember("remember my browser is Google Chrome")
    if os.name != "nt":
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    text = open(path).read()
    assert '[people]' in text and f'"sam" = "{SAM}"' in text and '"browser" = "Google Chrome"' in text
    again = M.Memory.load(path)
    assert (again.people, again.apps, again.sites) == (m.people, m.apps, m.sites)
    assert M.Memory.load(str(tmp_path / "none.toml")).people == {}
    assert M.default_path({"FASTCU_MEMORY": "/x/m.toml"}) == "/x/m.toml"
    assert M.default_path({"XDG_CONFIG_HOME": "/c"}) == os.path.join("/c", "fastcu", "memory.toml")


def test_a_file_that_cannot_be_read_is_never_written_over(tmp_path):
    path = tmp_path / "memory.toml"
    path.write_text("[people\nbroken")
    m = M.Memory.load(str(path))
    assert m.problem and m.people == {}
    n = m.remember("remember that Sam's email is sam@example.com")
    assert not n.ok and n.text == "Could not write the memory file" and m.people == {}
    assert path.read_text() == "[people\nbroken"


def test_forget_and_lookups(tmp_path):
    m = M.Memory(str(tmp_path / "memory.toml"))
    m.remember("remember sam lee's email is sam.lee@example.org")
    m.remember("remember my browser is chrome")
    assert m.person("Sam Lee") == ("sam lee", "sam.lee@example.org") and m.person("sam")[0] == "sam lee"
    m.remember("remember sam smith's email is s@example.org")
    assert m.person("sam") is None and m.longer_person("sam")       # two Sams: the first name is not enough
    assert m.site("GMail") == "https://mail.google.com/" and m.site("nowhere") is None
    assert m.forget("forget sam smith's email").text == "Forgot Sam Smith"
    assert m.forget("forget my browser").ok and m.apps == {}
    assert not m.forget("forget bob").ok
    assert M.Memory.load(m.path).people == {"sam lee": "sam.lee@example.org"}


def test_names_and_addresses_as_a_recogniser_hears_them(tmp_path):
    """Mac, 2026-12-15, recorded speech through the recogniser: "testperson's email" came back as "test persons
    email", the name later as "test person" and "tesperson", and "example dot com" once as "example com"."""
    m = M.Memory(str(tmp_path / "memory.toml"))
    n = m.remember("remember that test persons email is open dive test at example com")
    assert (n.ok, n.text, n.sub) == (True, "I’ll remember Test Persons’ email", "opendivetest@example.com")
    for said in ("test persons", "test person", "testperson", "tesperson", "Test Person's"):
        assert m.person(said) == ("test persons", "opendivetest@example.com"), said
    assert m.person("test") == ("test persons", "opendivetest@example.com")       # the first name, one person
    assert m.person("pest") is None and m.person("person") is None and m.person("") is None
    m.remember("remember sam's email is sam@example.com")
    m.remember("remember samm's email is samm@example.com")
    assert m.person("sam")[1] == "sam@example.com" and m.person("sams")[1] == "sam@example.com"
    m.remember("remember jordan lee's email is jl@example.com")
    m.remember("remember jordon ray's email is jr@example.com")
    assert m.person("jordan")[0] == "jordan lee" and m.person("jorden") is None   # two fit one letter off: neither
    assert M.spoken_email("sam at example com") == "sam@example.com"
    assert M.spoken_email("sam at example") is None and M.spoken_email("sam at example banana") is None
    SK.use(m)
    sk = SK.parse("write a draft to test person".split())
    assert sk.ready and sk.url.endswith("to=opendivetest@example.com")
    assert not SK.parse("write a draft to test".split()).ready                    # "test person" may be coming
    assert SK.parse("write a draft to tesperson".split()).ready


def test_spoken_addresses():
    assert M.spoken_email("sam at example dot com") == SAM and M.spoken_email("Sam@Example.com.") == SAM
    assert M.spoken_email("sam") is None and M.spoken_email("at dot com") is None
    assert M.spoken_site("vercel dot com slash dashboard") == "https://vercel.com/dashboard"
    assert M.spoken_site("http://localhost.test:3000/x") == "http://localhost.test:3000/x"
    assert M.spoken_site("chrome") is None and M.spoken_site(SAM) is None


def test_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FASTCU_MEMORY", str(tmp_path / "m.toml"))
    assert M.main(["remember", "sam's email is sam@example.com"]) == 0
    assert M.main([]) == 0 and f"people: sam = {SAM}" in capsys.readouterr().out
    assert M.main(["forget", "sam"]) == 0 and M.main(["remember", "nothing useful"]) == 1


# ---------------------------------------------------------------- the rules

def test_rules_are_off_without_a_memory():
    assert SK.active() is None and SK.aliases() is None
    assert SK.parse("go to gmail".split()) is None and not SK.holding(["write"])
    assert SK.memory_command(["remember", "this"]) is None


@pytest.mark.parametrize("words,kind,ready,url", [
    ("go to gmail", "site", True, "https://mail.google.com/"),
    ("and then open youtube", "site", True, "https://www.youtube.com/"),
    ("go to google drive", "site", True, "https://drive.google.com/"),
    ("go to google", "site", False, "https://www.google.com/"),          # "google drive" may be coming
    ("go to the gmail", "site", False, "https://mail.google.com/"),     # after an article more may come
    ("write a draft to sam", "draft", True, "https://mail.google.com/mail/?view=cm&fs=1&to=sam@example.com"),
    ("and write a draft to Sam,", "draft", True, "https://mail.google.com/mail/?view=cm&fs=1&to=sam@example.com"),
    ("compose a new email to sam", "draft", True, None), ("email sam", "draft", True, None),
    ("draft an e-mail for sam", "draft", True, None), ("new email to sam", "draft", True, None),
    ("start a message in gmail to sam", "draft", True, None),
    ("write a draft to jo@example.com", "draft", False, "https://mail.google.com/mail/?view=cm&fs=1&to=jo@example.com"),
    ("write a draft to jo at example dot com", "draft", False, None),
    ("write a draft to bob", "draft", False, "")])
def test_parse(mem, words, kind, ready, url):
    sk = SK.parse(words.split())
    assert sk is not None and (sk.kind, sk.ready) == (kind, ready), sk
    if url is not None:
        assert sk.url == url
    assert bool(sk.problem) == (words.endswith("bob"))
    assert not SK.holding(words.split())


@pytest.mark.parametrize("words", [
    "go to downloads", "type go to gmail", "write hello world", "write a draft of the proposal", "gmail",
    "write a message to sam", "close gmail", "email", "play gmail", "send an email to sam", ""])
def test_parse_leaves_everything_else_to_the_models(mem, words):
    assert SK.parse(words.split()) is None


def test_holding_while_a_draft_command_may_still_come(mem):
    for words in ("write", "write a", "write a draft", "and write a draft to", "compose an", "new", "email",
                  "write a message", "write a message in"):
        assert SK.holding(words.split()) and SK.parse(words.split()) is None, words
    for words in ("write hello", "new folder", "write a draft of", "open", "write a message to"):
        assert not SK.holding(words.split()), words


def test_a_draft_uses_the_gmail_account_the_memory_names_and_waits_on_a_longer_name(mem):
    mem.remember("remember gmail is mail.google.com/mail/u/1/")
    mem.remember("remember sam lee's email is sam.lee@example.org")
    sk = SK.parse("write a draft to sam".split())
    assert sk.url == "https://mail.google.com/mail/u/1/?view=cm&fs=1&to=sam@example.com" and not sk.ready
    sk = SK.parse("write a draft to sam lee".split())
    assert sk.ready and sk.url.endswith("to=sam.lee@example.org") and sk.label[0] == "Start a draft to Sam Lee"
    assert SK.parse("go to gmail".split()).url == "https://mail.google.com/mail/u/1/"


APPS = [Candidate("app:Aside", "app", "Aside", tier="look"), Candidate("app:Google Chrome", "app", "Google Chrome", tier="look"),
        Candidate("app:Spotify", "app", "Spotify", tier="look"), Candidate("app:Music", "app", "Music", tier="look")]


def test_app_names_you_use(mem):
    al = SK.aliases()
    assert al == {("browser",): "Aside", ("web", "browser"): "Aside"}
    for words in ("open my browser", "open the browser", "open browser", "and then pull up my web browser"):
        assert F.app_hit(APPS, words.split(), al) == "app:Aside", words
    assert F.app_hit(APPS, "open my browser".split()) is None            # no memory: the rule as it was
    mem.remember("remember my browser is chrome")                         # part of one app's name is enough
    mem.remember("remember my music app is spotify")
    al = SK.aliases()
    assert F.app_hit(APPS, "open my browser".split(), al) == "app:Google Chrome"
    assert F.app_hit(APPS, "open my music app".split(), al) == "app:Spotify"   # the owner's name wins
    assert F.app_hit(APPS, "open music".split(), al) == "app:Music"
    assert F.app_hit(APPS, "open my editor".split(), al) is None
    assert SK.browser() == "chrome"


# ---------------------------------------------------------------- in the policy: no model call

NEW = "menu:file.new"
CTX = Context(id="scr", front_app="Aside", candidates=APPS + [
    Candidate(NEW, "menu", "File > New"),
    Candidate(WEB, "route", "Open website", slots=["url"], tier="look"),
    Candidate("route:type", "route", "Type text", slots=["text"])])


def policy(small=None, big=None, **kw):
    st = load_settings("eager", "95", fast_path=True, pair="v2", live_text=True, text_start="hold", **kw)
    b = Model(big or {})
    return WhenbigPolicy(Model(small or {}), b, st), b


def feed(p, words, eos=False):
    out = []
    p.begin(CTX)
    for w in words.split():
        out += p.hear(w)
    return out + (p.end_of_speech() if eos else [])


def test_a_known_site_opens_at_its_name(mem):
    p, big = policy()
    ds = feed(p, "and go to gmail")
    d = ds[-1]
    assert (d.answer, d.who, d.terminal, d.own, d.late, d.big_called) == (WEB, "rule:skill", True, True, None, False)
    assert all(x.answer == NOT_YET for x in ds[:-1]) and big.calls == [] and p.committed


def test_a_draft_opens_at_the_name_and_nothing_acts_before_it(mem):
    eager = {w: {NEW: 9.0, NOT_YET: -9.0} for w in ("write", "write a", "write a draft", "write a draft to")}
    p, big = policy(small=eager, big={k: {NEW: 0.99, NOT_YET: 0.0001} for k in eager})
    ds = feed(p, "write a draft to sam")
    assert [d.answer for d in ds[:-1]] == [NOT_YET] * 4 and "rule:wait" in {d.who for d in ds[:-1]}
    assert not any(d.typing for d in ds)
    assert (ds[-1].answer, ds[-1].who, ds[-1].own) == (WEB, "rule:skill", True)
    SK.use(None)                                   # the same models without the memory: they act at "write"
    p, _ = policy(small=eager, big={k: {NEW: 0.99, NOT_YET: 0.0001} for k in eager})
    assert feed(p, "write")[0].answer == NEW


def test_an_unknown_person_is_answered_at_the_end_only(mem):
    p, big = policy()
    ds = feed(p, "write a draft to bob", eos=True)
    assert [d.answer for d in ds[:-1]] == [NOT_YET] * 5
    d = ds[-1]
    assert (d.answer, d.who, d.terminal, d.own, d.end_known) == (WEB, "rule:skill-end", True, False, True)
    assert big.calls == []


def test_an_app_named_as_the_recogniser_writes_it(mem, monkeypatch):
    """Live voice only: "cap cut" opens CapCut at "cut"; a name one sound off ("ark") opens only when the step
    ends there, and the models may act before that as always."""
    apps = [Candidate(id=f"app:{a.lower()}", kind="app", text=a, tier="look") for a in ("CapCut", "Arc", "Steam")]
    monkeypatch.setattr(CTX, "candidates", list(CTX.candidates) + apps)
    p, big = policy()
    ds = feed(p, "open cap cut")
    assert (ds[-1].answer, ds[-1].who, ds[-1].own) == ("app:capcut", F.WHO_HEARD, True) and big.calls == []
    p, big = policy()
    ds = feed(p, "then open ark", eos=True)
    assert all(d.answer == NOT_YET for d in ds[:-1])
    assert (ds[-1].answer, ds[-1].who, ds[-1].end_known) == ("app:arc", F.WHO_HEARD, True)
    SK.use(None)                                                                 # no memory in use: the models decide
    p, _ = policy()
    assert feed(p, "then open ark", eos=True)[-1].who != F.WHO_HEARD


def test_without_a_memory_the_models_decide_as_before():
    p, big = policy()
    ds = feed(p, "go to gmail", eos=True)
    assert all(d.who not in ("rule:skill", "rule:skill-end", "rule:wait") for d in ds) and big.calls


# ---------------------------------------------------------------- in the hands: what is opened

def test_site_and_draft_plans_open_the_right_address(mem, world, screen, hands, monkeypatch):
    monkeypatch.setattr(H, "COMPOSE_WAIT_S", 0.05)
    monkeypatch.setattr(H, "COMPOSE_POLL_S", 0.01)
    p = hands.plan(cand(screen, WEB), screen, "and go to gmail")
    assert (p.slots, p.slots_source, p.label, p.target_app) == ({"url": "gmail"}, "memory", ("Open Gmail", "Opened Gmail"), "web")
    assert hands.execute(p, dry_run=True).status == H.DRY_RUN and world.ran == []
    assert hands.execute(p, dry_run=False).status == H.DONE
    assert world.ran[-1] == ["/usr/bin/open", "https://mail.google.com/"]
    p = hands.plan(cand(screen, WEB), screen, "write a draft to sam")
    assert p.what == "new Gmail draft to Sam (not sent)" and p.label[0] == "Start a draft to Sam"
    r = hands.execute(p, dry_run=False)
    assert r.status == H.DONE and r.post_check == "the page did not show a field to type into"
    assert world.ran[-1] == ["/usr/bin/open", "https://mail.google.com/mail/?view=cm&fs=1&to=sam@example.com"]
    n = len(world.ran)
    p = hands.plan(cand(screen, WEB), screen, "write a draft to bob")
    r = hands.execute(p, dry_run=False)
    assert r.status == H.FAILED and r.reason.startswith("no email saved for Bob") and len(world.ran) == n
    mem.remember("remember my browser is Google Chrome")       # a browser the memory names: `open -a`
    argv, run = [], hands.ops.run
    monkeypatch.setattr(hands.ops, "run", lambda a, **k: (argv.append(list(a)), run(a, **k))[1])
    hands.execute(hands.plan(cand(screen, WEB), screen, "open youtube"), dry_run=False)
    assert argv[-1] == ["/usr/bin/open", "-a", "Google Chrome", "https://www.youtube.com/"]
    hands.execute(hands.plan(cand(screen, WEB), screen, "open my site dot com"), dry_run=False)   # not a known site
    assert argv[-1] == ["/usr/bin/open", "-a", "Google Chrome", "https://mysite.com"]
    assert not any(e for e in world.events) and world.performed == []          # nothing typed, nothing pressed


class ComposeOps:
    """A browser whose focus moves: the address bar while the page loads, then Gmail's To field; Tab goes on
    to Subject and to the message body."""

    def __init__(self, loading_polls=2, fields=("To recipients", "Subject", "Message Body")):
        self.fields = [("bar", "AXTextField", "Address and search bar", False)] + \
            [(f, "AXTextArea" if f == "Message Body" else "AXTextField", f, True) for f in fields]
        self.at, self.loading, self.keys, self.waits = 0, loading_polls, [], 0

    def front(self):
        return {"pid": 800, "name": "Aside"}

    def focused_element(self, pid):
        if self.at == 0 and self.loading <= 0:
            self.at = 1
        self.loading -= 1
        return self.fields[self.at]

    def attr(self, el, name):
        if el == "web":
            return {"AXRole": "AXWebArea"}.get(name)
        if el == "window":
            return {"AXRole": "AXWindow"}.get(name)
        return {"AXRole": el[1], "AXDescription": el[2], "AXParent": "web" if el[3] else "window"}.get(name)

    def key(self, combo):
        self.keys.append(combo)
        self.at = min(self.at + 1, len(self.fields) - 1)

    def wait(self, s):
        self.waits += 1


def test_a_draft_waits_for_the_page_and_puts_the_cursor_in_the_message():
    ops = ComposeOps()
    assert H.Hands(ops)._wait_compose() == "the draft is open, the cursor is in the message"
    assert ops.keys == ["tab", "tab"] and ops.waits >= 3
    ops = ComposeOps(loading_polls=0, fields=("Message Body",))
    assert "cursor is in the message" in H.Hands(ops)._wait_compose() and ops.keys == []
    ops = ComposeOps(fields=("To recipients", "Cc", "Bcc", "Subject", "Other"))
    assert H.Hands(ops)._wait_compose() == "the draft is open; the cursor may not be in the message"
    assert ops.keys == ["tab"] * 3                                 # bounded: never more than three



def test_a_draft_asks_the_chromium_browser_for_its_page_once():
    class Chromium(ComposeOps):                                    # refuses the manual flag, as some versions do
        def __init__(self):
            super().__init__()
            self.set = []

        def app_element(self, pid):
            return ("app", pid)

        def set_attr(self, el, name, value):
            self.set.append((el, name, value))
            return -25205 if name == "AXManualAccessibility" else 0
    ops = Chromium()
    assert "cursor is in the message" in H.Hands(ops)._wait_compose()
    assert ops.set == [(("app", 800), "AXManualAccessibility", True), (("app", 800), "AXEnhancedUserInterface", True)]


def test_a_draft_focuses_the_message_body_directly_as_on_the_real_page():
    # Gmail on the Mac (Aside, 2026-12-15): the focus lands in Subject, and Tab from there goes to a page group,
    # not the body; the body takes AXFocused. No key is pressed.
    class Gmail(ComposeOps):
        def __init__(self):
            super().__init__(loading_polls=1, fields=("Subject",))
            self.body = ("body", "AXTextArea", "Message Body", True)
            self.set = []

        def app_element(self, pid):
            return "app"

        def attr(self, el, name):
            if el == "app":
                return {"AXFocusedWindow": "window"}.get(name)
            if el == "window" and name == "AXChildren":
                return ["web"]
            if el == "web" and name == "AXChildren":
                return [self.fields[-1], self.body]
            return super().attr(el, name)

        def focused_element(self, pid):
            return self.body if ("body", "AXFocused", True) in self.set else super().focused_element(pid)

        def set_attr(self, el, name, value):
            self.set.append((el[0] if isinstance(el, tuple) else el, name, value))
            return 0
    ops = Gmail()
    assert H.Hands(ops)._wait_compose() == "the draft is open, the cursor is in the message"
    assert ops.keys == [] and ("body", "AXFocused", True) in ops.set

# ---------------------------------------------------------------- the page in front (no new tab)

def E(role, label="", children=(), **kw):
    el = {"AXRole": role, "AXDescription": label, "AXChildren": list(children), **kw}
    for c in el["AXChildren"]:
        c["AXParent"] = el
    return el


class PageOps:
    """A browser (pid 800) with one page. Elements are dicts; the keyboard focus starts in the address bar.
    `on_press`: what pressing a button does (Gmail's Compose puts the cursor in To)."""

    def __init__(self, url, nodes, on_press=None, deaf=()):
        self.bar = E("AXTextField", "Address and search bar")
        self.web = E("AXWebArea", "", nodes, AXURL=url, AXSize=(1100, 800))
        side = E("AXWebArea", "", [E("AXTextField", "Ask Aside")], AXURL="https://panel.example/", AXSize=(300, 800))
        self.win = E("AXWindow", "", [E("AXToolbar", "", [self.bar]), side, self.web])   # a side panel comes first
        self.app = {"AXFocusedWindow": self.win}
        self.focus, self.on_press, self.deaf = self.bar, on_press, deaf       # deaf: labels that ignore AXFocused
        self.typed, self.keys, self.pressed, self.clicks, self.ran, self.set = [], [], [], [], [], []

    def front(self):
        return {"pid": 800, "name": "Aside"}

    def app_element(self, pid):
        return self.app

    def attr(self, el, name):
        return el.get(name)

    def focused_element(self, pid):
        return self.focus

    def set_attr(self, el, name, value):
        self.set.append((el.get("AXDescription", "app"), name))
        if name == "AXFocused" and el.get("AXDescription") not in self.deaf:
            self.focus = el
        return 0

    def perform(self, el, action="AXPress"):
        self.pressed.append(el["AXDescription"] or el.get("AXTitle"))
        if self.on_press:
            self.on_press(self, el)
        return 0

    def click(self, x, y):
        self.clicks.append((x, y))
        for el in self.all():
            pos, size = el.get("AXPosition"), el.get("AXSize")
            if pos and size and pos[0] <= x <= pos[0] + size[0] and pos[1] <= y <= pos[1] + size[1]:
                self.focus = el

    def all(self, el=None):
        el = el or self.web
        yield el
        for c in el["AXChildren"]:
            yield from self.all(c)

    def type_text(self, text):
        self.typed.append((self.focus["AXDescription"], text))
        self.focus["AXValue"] = text if self.keys[-1:] == ["cmd-a"] else (self.focus.get("AXValue") or "") + text

    def key(self, combo):
        self.keys.append(combo)

    def wait(self, s):
        pass

    def run(self, argv, **kw):
        import subprocess
        self.ran.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, "", "")


def linkedin(**kw):
    return PageOps("https://www.linkedin.com/feed/", [
        E("AXLink", "Home"), E("AXGroup", "", [E("AXComboBox", "Search", AXPosition=(300, 110), AXSize=(280, 34))]),
        E("AXTextArea", "Start a post")], **kw)


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(H, "PAGE_WAIT_S", 0.03)
    monkeypatch.setattr(H, "PAGE_POLL_S", 0.005)
    monkeypatch.setattr(H, "COMPOSE_WAIT_S", 0.03)
    monkeypatch.setattr(H, "COMPOSE_POLL_S", 0.005)


def test_search_uses_the_search_field_of_the_page_in_front(quick):
    """Owner, 2026-12-15: "on linkedin it searched through google instead of just typing and pressing enter in
    the linkedin searchbar"."""
    ops = linkedin()
    p = H.Plan("route:web.search", "route", "", "web")
    r = H.Hands(ops)._route(p, "web_search", "jane doe", None, here=True)
    assert r.status == H.DONE and r.post_check == "searched www.linkedin.com with its own search field"
    assert ops.typed == [("Search", "jane doe")] and ops.keys == ["return"] and ops.ran == []
    r = H.Hands(ops)._route(p, "aside_search", "sam test", None, here=True)   # an earlier search is replaced
    assert ops.keys == ["return", "cmd-a", "return"] and ops.focus["AXValue"] == "sam test" and ops.ran == []
    ops = linkedin(deaf=("Search",))                       # the field ignores AXFocused: a click in its middle
    assert H.Hands(ops)._search_here("jane doe") and ops.clicks == [(440.0, 127.0)] and ops.typed == [("Search", "jane doe")]
    ops = linkedin()                                       # "search the web for ...": the web, as before
    r = H.Hands(ops)._route(p, "web_search", "jane doe", None, here=False)
    assert ops.typed == [] and ops.ran == [["/usr/bin/open", "https://www.google.com/search?q=jane+doe"]]


def test_search_goes_to_the_web_when_the_page_has_no_search_field_or_no_page_is_in_front(quick, world, screen, hands):
    ops = PageOps("https://example.com/", [E("AXLink", "Home"), E("AXTextField", "Your name")])
    p = H.Plan("route:web.search", "route", "", "web")
    H.Hands(ops)._route(p, "web_search", "jane doe", None, here=True)
    assert ops.typed == [] and ops.keys == [] and ops.ran == [["/usr/bin/open", "https://www.google.com/search?q=jane+doe"]]
    p = hands.plan(cand(screen, "route:web.search"), screen, "search for jane doe")       # Finder is in front
    assert "in the page in front" in p.what
    assert hands.execute(p, dry_run=False).status == H.DONE
    assert world.ran[-1] == ["/usr/bin/open", "https://www.google.com/search?q=jane+doe"]
    assert not any(e for e in world.events)                # nothing was typed into Finder's own search field
    assert "in the page in front" not in hands.plan(cand(screen, "route:web.search"), screen, "google jane doe").what


@pytest.mark.parametrize("pending,query,web", [
    ("search for jane doe", "jane doe", False), ("search jane doe", "jane doe", False),
    ("look up jane doe", "jane doe", False), ("search for google pixel", "google pixel", False),
    ("search the web for jane doe", "jane doe", True), ("google jane doe", "jane doe", True),
    ("search for jane doe on google", "jane doe", True), ("search online for jane doe", "jane doe", True),
    ("and search google for web design", "web design", True)])
def test_the_web_is_used_when_it_is_asked_for_by_name(pending, query, web):
    assert H.web_said(pending, query) is web


def gmail(compose=True, to_label="To recipients", **kw):
    def press(ops, el):
        if el["AXDescription"] == "Compose":
            ops.focus = ops.to
    ops = PageOps("https://mail.google.com/mail/u/0/#inbox", [], on_press=press, **kw)
    ops.to = E("AXComboBox", to_label)
    ops.body = E("AXTextArea", "Message Body")
    kids = ([E("AXButton", "Compose")] if compose else []) + [
        E("AXTextField", "Search mail"), E("AXGroup", "", [ops.to, E("AXTextField", "Subject"), ops.body, E("AXButton", "Send")])]
    for k in kids:
        k["AXParent"] = ops.web
    ops.web["AXChildren"] = kids
    return ops


def test_a_draft_uses_compose_of_the_gmail_page_in_front_and_opens_no_tab(mem, quick):
    """Owner, 2026-12-15: "when I tell it to draft an email, it will open a new page to draft instead of just
    opening a draft on the current page"."""
    sk = SK.parse("write a draft to sam".split())
    ops, p = gmail(), H.Plan(WEB, "route", sk.what, "web")
    r = H.Hands(ops)._open_known(p, sk)
    assert r.status == H.DONE and r.post_check == "the draft is open in the Gmail page in front, the cursor is in the message"
    assert ops.pressed == ["Compose"] and ops.typed == [("To recipients", SAM)] and ops.focus is ops.body
    assert ops.ran == [] and ops.keys == []                # no new tab; no Return, nothing near Send
    ops = gmail(to_label="")                               # Gmail does not always label To: the field the new draft
    assert "cursor is in the message" in H.Hands(ops)._open_known(p, sk).post_check       # moved the cursor to
    assert ops.typed == [("", SAM)] and ops.ran == [] and ops.focus is ops.body
    ops = gmail(compose=False)                             # Gmail in front, but no Compose button to press: the address
    r = H.Hands(ops)._open_known(p, sk)
    assert ops.ran == [["/usr/bin/open", f"https://mail.google.com/mail/?view=cm&fs=1&to={SAM}"]] and ops.typed == []
    ops = linkedin()                                       # another site in front: the address, as before
    H.Hands(ops)._open_known(p, sk)
    assert ops.ran == [["/usr/bin/open", f"https://mail.google.com/mail/?view=cm&fs=1&to={SAM}"]]
    assert ops.pressed == [] and ops.typed == []


def test_the_draft_command_in_the_words_a_recogniser_writes_for_it(mem):
    """Earlybird on synthetic speech (results/names-probe-v1): "write a draft to" came back as "right a draught
    to", "ride a draft to", "rite a draught to". Same sounds: read as the mail words where a mail word follows."""
    for said in ("right a draught to sam", "ride a draft to sam", "rite a draught to sam", "write an e mail to sam",
                 "righter draft to sam"):
        sk = SK.parse(said.split())
        assert sk is not None and sk.kind == "draft" and sk.ready and sk.url.endswith("to=" + SAM), said
    for said in ("right now", "right click", "ride a bike to sam", "right a wrong", "turn right"):
        assert SK.parse(said.split()) is None, said
    assert SK.holding("right a draught".split()) and not SK.holding("right click".split())


def test_a_name_the_recogniser_spelt_its_own_way_finds_the_person_by_sound(tmp_path):
    """Owner, 2026-12-15: "it was suhaas ... it spelled it as sue hoss"."""
    m = M.Memory(str(tmp_path / "memory.toml"))
    m.remember("remember that suhaas's email is s@example.com")
    for said in ("sue hoss", "sue hoss's", "su haas", "suhas", "so has", "sue us", "soos"):   # "sue us": a Mac voice
        assert m.person(said) == ("suhaas", "s@example.com"), said
    for said in ("sue", "the house", "sam", "hoss", "us"):
        assert m.person(said) is None, said
    SK.use(m)
    sk = SK.parse("write a draft to sue hoss".split())
    assert sk.ready and sk.label[0] == "Start a draft to Suhaas" and sk.url.endswith("to=s@example.com")
    assert not SK.parse("write a draft to sue".split()).ready
    assert SK.parse("write a draft to sue us".split()).url.endswith("to=s@example.com")
    assert not SK.parse("write a draft to sue us today".split()).url      # the loosest match: the whole name only
    m.remember("remember that sahas's email is other@example.com")       # two people sound alike: neither
    assert m.person("sue hoss") is None
    m2 = M.Memory(str(tmp_path / "m2.toml"))                              # saved by voice, asked for by its spelling
    m2.remember("remember that sue hoss's email is s@example.com")
    assert m2.person("suhaas") == ("sue hoss", "s@example.com")


# ---------------------------------------------------------------- in the session and the interface

def session(world, tmp_path, dry_run=False, observer=None):
    reader = ax.MacReader()
    out = []
    st = load_settings("eager", "95", fast_path=True, pair="v2", live_text=True, text_start="hold")
    small, big = Model({}), Model({})
    sess = Session(WhenbigPolicy(small, big, st), Capturer(reader, app_scanner=lambda: world.installed),
                   H.Hands(MacOps(reader)), trace=TR.Trace(None), out=out.append, dry_run=dry_run, settle_s=0,
                   observer=observer)
    return sess, out, (small, big)


def test_remember_is_taken_by_the_memory_with_no_screen_and_no_model(mem, world, tmp_path):
    sess, out, (small, big) = session(world, tmp_path)
    sess.run(LineSource(["please remember that Jo's email is jo at example dot com", "forget sam's email",
                         "remember to buy milk"]))
    assert mem.people == {"jo": "jo@example.com"} and M.Memory.load(mem.path).people == mem.people
    notes = [e for e in sess.trace.events if e["event"] == "memory"]
    assert [(n["what"], n["ok"], n["text"]) for n in notes] == [
        ("remember", True, "I’ll remember Jo’s email"), ("forget", True, "Forgot Sam"),
        ("remember", False, "I can remember emails, apps and sites")]
    assert big.calls == [] and small.calls == ["please"]          # only the lead word before "remember"
    assert [e["event"] for e in sess.trace.events].count("end") == 3
    assert not [e for e in sess.trace.events if e["event"] in ("plan", "result", "decision") and e.get("answer") != NOT_YET]


def test_show_me_reads_a_remember_and_saves_nothing(mem, world, tmp_path):
    sess, out, _ = session(world, tmp_path, dry_run=True)
    sess.run(LineSource(["remember that Jo's email is jo@example.com"]))
    assert "jo" not in mem.people and "  [memory] I’ll remember Jo’s email: Show me: not saved" in out


def test_the_whole_sentence_browser_gmail_draft(mem, world, tmp_path, monkeypatch):
    monkeypatch.setattr(H, "COMPOSE_WAIT_S", 0.03)
    monkeypatch.setattr(H, "COMPOSE_POLL_S", 0.01)
    sess, out, (small, big) = session(world, tmp_path)
    sess.run(LineSource(["open my browser and go to gmail and write a draft to sam"]))
    assert world.opened == ["Aside"], "\n".join(out)
    assert world.ran[-2:] == [["/usr/bin/open", "https://mail.google.com/"],
                              ["/usr/bin/open", "https://mail.google.com/mail/?view=cm&fs=1&to=sam@example.com"]]
    fires = [e for e in sess.trace.events if e["event"] == "fire"]
    assert [(f["candidate"], f["who"], f["own"]) for f in fires] == [
        ("app:Aside", "rule:app", True), (WEB, "rule:skill", True), (WEB, "rule:skill", True)]
    assert big.calls == []                                         # three steps, no 2B call
    assert world.events == [] and world.performed == []           # nothing typed, nothing pressed: no Send


def test_a_folder_of_the_home_folder_opens_from_any_app_at_the_word_folder(mem, world, tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    (home / "Documents" / "Tax Returns").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    sk = SK.parse("and open the downloads folder".split())
    assert (sk.kind, sk.ready, sk.url, sk.label) == ("folder", True, str(home / "Downloads"),
                                                     ("Open the Downloads folder", "Opened the Downloads folder"))
    assert SK.parse("go to my tax returns folder".split()).url == str(home / "Documents" / "Tax Returns")
    for words in ("open the taxes folder", "open the downloads", "open folder", "new folder", "close the downloads folder"):
        assert SK.parse(words.split()) is None, words                 # no such folder, or no such command: the models
    sess, out, (small, big) = session(world, tmp_path)
    sess.run(LineSource(["go to the downloads folder and go to gmail"]))
    assert world.ran == [["/usr/bin/open", str(home / "Downloads")], ["/usr/bin/open", "https://mail.google.com/"]]
    plans = [e for e in sess.trace.events if e["event"] == "plan"]
    assert plans[0]["label"] == ["Open the Downloads folder", "Opened the Downloads folder"] and big.calls == []


def test_dot_com_after_a_site_that_opened_at_its_name_is_dropped(mem, world, tmp_path):
    sess, out, (small, big) = session(world, tmp_path)
    sess.run(LineSource(["go to gmail dot com", "open youtube dot com and go to github", "go to gmail dot"]))
    assert world.ran == [["/usr/bin/open", u] for u in ("https://mail.google.com/", "https://www.youtube.com/",
                                                        "https://github.com/", "https://mail.google.com/")]
    assert not [c for c in small.calls if "dot" in c.split() or "com" in c.split()]     # no step starts on them
    assert big.calls == [] and sess.dot is None


def test_the_interface_says_it_in_the_rules_own_words(mem, world, tmp_path):
    from fastcu.ui.engine import Translator
    seen = []
    sess, out, _ = session(world, tmp_path, dry_run=True, observer=Translator(seen.append))
    sess.run(LineSource(["go to gmail", "write a draft to bob", "remember that my browser is chrome"]))
    acts = [e for e in seen if e["type"] == "action"]
    assert [(a["label"], a["past"], a["would"]) for a in acts] == [
        ("Open Gmail", "Opened Gmail", "Would open Gmail"),
        ("Start a draft to Bob", "Started a draft to Bob", "Would start a draft to Bob")]
    res = [e for e in seen if e["type"] == "result"]
    assert (res[0]["status"], res[0]["label"]) == ("dry_run", "Would open Gmail")
    assert (res[1]["status"], res[1]["label"], res[1]["why"]) == ("failed", "Couldn’t start a draft to Bob", "no email saved for Bob")
    (note,) = [e for e in seen if e["type"] == "note"]
    assert (note["text"], note["sub"], note["tone"]) == ("I’ll use Chrome as your browser", "Show me: not saved", "")


# ---------------------------------------------------------------- a name spelled out, and names as written

def test_a_name_can_be_spelled_out_and_is_then_written_that_way(tmp_path):
    """Owner, 2026-12-15: "could i say something like suhaas spelled s u h a a s" and "it still misspells sue
    hoss for suhaas"."""
    for said, want in (("s u h a a s", "suhaas"), ("S-U-H-A-A-S", "suhaas"), ("es you aitch double a es", "suhaas"),
                       ("s u h a as", "suhaas"), ("suhaas", "suhaas"), ("double you e s", "wes"),
                       ("p r i y a", "priya"), ("capital n i a m h", "niamh")):
        assert M.spoken_letters(said) == want, said
    for said in ("", "x", "something else entirely", "a"):
        assert M.spoken_letters(said) is None, said
    m = M.Memory(str(tmp_path / "memory.toml"))
    n = m.remember("sue hoss spelled s u h a a s")
    assert n.ok and m.names == {"suhaas": "sue hoss"} and "Suhaas" in n.text and "sue hoss" in n.sub
    assert m.remember("remember that sue us is spelled suhaas").ok and m.names == {"suhaas": "sue hoss | sue us"}
    assert m.remember("suhaas spelled s u h a a s").ok and m.names == {"suhaas": "sue hoss | sue us"}
    assert not m.remember("sue hoss spelled something else entirely").ok
    assert M.Memory.load(str(tmp_path / "memory.toml")).heard_as() == {("sue", "hoss"): "suhaas", ("sue", "us"): "suhaas"}
    SK.use(m)
    w = lambda s: [(x, 0.9) for x in s.split()]                      # noqa: E731
    t = lambda h: " ".join(x for x, _ in h)                          # noqa: E731
    # what was said to be heard for the name is written as the name, anywhere
    assert t(SK.rewrite_heard(w("type hi sue hoss see you at five"))) == "type hi suhaas see you at five"
    assert t(SK.rewrite_heard(w("search for sue us on linkedin"))) == "search for suhaas on linkedin"
    assert t(SK.rewrite_heard(w("open spotify"))) == "open spotify"
    assert "suhaas" in SK.known_names()                              # and the recogniser leans to it
    assert m.forget("forget suhaas").ok and m.names == {}
    # the command is taken by the memory when "spelled" comes after a short name, not after a command verb
    assert SK.memory_command("sue hoss spelled".split()) == "spell"
    assert SK.memory_command("sue hoss is spelled".split()) == "spell"
    assert SK.memory_command("type the word is spelled".split()) is None
    assert SK.memory_command("spelled".split()) is None
    assert SK.memory_command("remember that sue hoss is spelled".split()) == "remember"


def test_a_stored_persons_name_is_written_right_where_a_name_is_expected(tmp_path):
    m = M.Memory(str(tmp_path / "memory.toml"))
    m.remember("remember that suhaas rao's email is s@example.com")
    SK.use(m)
    w = lambda s: [(x, 0.9) for x in s.split()]                      # noqa: E731
    t = lambda h: " ".join(x for x, _ in h)                          # noqa: E731
    assert t(SK.rewrite_heard(w("write a draft to sue hoss"))) == "write a draft to suhaas"
    assert t(SK.rewrite_heard(w("search for sue hoss on linkedin"))) == "search for suhaas on linkedin"
    assert t(SK.rewrite_heard(w("type hi sue hoss"))) == "type hi suhaas"
    assert t(SK.rewrite_heard(w("email suhas rao about lunch"))) == "email suhaas rao about lunch"
    # not where no name is expected: ordinary words that sound alike stay
    assert t(SK.rewrite_heard(w("i want to see his notes"))) == "i want to see his notes"
    assert t(SK.rewrite_heard(w("so has anyone seen it"))) == "so has anyone seen it"
    assert t(SK.rewrite_heard(w("write a draft to suhaas"))) == "write a draft to suhaas"
    conf = SK.rewrite_heard([("draft", 0.9), ("to", 0.9), ("sue", 0.4), ("hoss", 0.7)])
    assert conf == [("draft", 0.9), ("to", 0.9), ("suhaas", 0.4)]    # as sure as its least sure part
    SK.use(None)
    assert SK.rewrite_heard(w("draft to sue hoss")) == w("draft to sue hoss")        # no memory in use: untouched


def test_a_spelled_name_is_written_right_as_the_words_come(tmp_path):
    import numpy as np
    from fastcu.live import voice as V

    class Rec:                                                       # hypotheses as given, one per block
        def __init__(self, hyps):
            self.hyps = hyps

        def start(self):
            self.i = 0

        def feed(self, c):
            self.i += 1
            return [self.hyps[min(self.i, len(self.hyps)) - 1]]

        def finish(self):
            return self.hyps[-1]
    m = M.Memory(str(tmp_path / "memory.toml"))
    m.remember("sue hoss spelled s u h a a s")
    SK.use(m)
    hyps = [[("draft", 0.95)], [("draft", 0.95), ("to", 0.95)], [("draft", 0.95), ("to", 0.95), ("sue", 0.95)],
            [("draft", 0.95), ("to", 0.95), ("sue", 0.95), ("hoss", 0.95)]]
    li = V.Listener(Rec(hyps), vad=lambda b: True)
    li.rewrite = SK.rewrite_heard
    heard = []
    for _ in range(4):
        heard += li.push(np.zeros(V.STEP, np.float32))
    heard += li.close()
    assert [h.text for h in heard if h.kind == V.WORD] == ["draft", "to", "suhaas"]


def test_spelled_is_taken_by_the_memory_in_the_session(mem, world, tmp_path):
    sess, out, (small, big) = session(world, tmp_path)
    sess.run(LineSource(["sue hoss spelled s u h a a s", "remember that pre ya is spelled p r i y a"]))
    assert mem.names == {"suhaas": "sue hoss", "priya": "pre ya"} and M.Memory.load(mem.path).names == mem.names
    notes = [e for e in sess.trace.events if e["event"] == "memory"]
    assert [(n["what"], n["ok"], n["text"]) for n in notes] == [
        ("remember", True, "I’ll write Suhaas"), ("remember", True, "I’ll write Priya")]
    assert not world.opened and not world.ran and not world.performed       # nothing was done on the screen


def test_play_as_the_first_word_is_written_right_before_some():
    """Owner's recordings, 2026-12-15: "Play some jazz on Spotify" was heard as "please some jazz on on
    spotify" and "place some jazz on spotify"."""
    SK.use(None)
    hyp = lambda s: [(w, 0.9) for w in s.split()]
    said = lambda h: " ".join(w for w, _ in SK.rewrite_heard(h))
    assert said(hyp("please some jazz on on spotify")) == "play some jazz on on spotify"
    assert said(hyp("place some jazz on spotify")) == "play some jazz on spotify"
    assert said(hyp("plays music")) == "play music"
    # after "and", and with Spotify named before it (his demo line, heard twice this way)
    assert said(hyp("open spotify and place some jazz")) == "open spotify and play some jazz"
    assert said(hyp("open spotify and place him jazz")) == "open spotify and play some jazz"
    assert said(hyp("open spotify and place kind of blue")) == "open spotify and play kind of blue"
    assert said(hyp("open spotify and place")) == "open spotify and place"          # the last word may still change
    assert said(hyp("open spotify and please play some jazz")) == "open spotify and please play some jazz"
    assert said(hyp("open notes and place him first")) == "open notes and place him first"
    # "open spotify" heard as "opens modify"
    assert said(hyp("opens modify")) == "open spotify" and said(hyp("um opens modify and place some jazz")) == \
        "um open spotify and play some jazz"
    assert said(hyp("modify this note")) == "modify this note" and said(hyp("opens")) == "opens"
    # Spotify in front at the last screen read: the first word of the next command ("pray kind of blue")
    assert said(hyp("pray kind of blue")) == "pray kind of blue"
    SK.front("Spotify")
    assert said(hyp("pray kind of blue")) == "play kind of blue" and said(hyp("fray so what")) == "play so what"
    assert said(hyp("please pause")) == "please pause"
    SK.front("Finder")
    # a real "please", and the word anywhere else, stay
    for keep in ("please open spotify", "please", "please me", "open my place some day", "place the order"):
        assert said(hyp(keep)) == keep


def test_filler_words_before_a_command_are_not_part_of_it(mem, world, tmp_path):
    """Owner, 2026-12-15: "Sometimes ill say filler words like 'Ah great can you open my browser' and it should
    still understand what to do"."""
    sess, out, (small, big) = session(world, tmp_path)
    sess.run(LineSource(["ah great can you open my browser", "okay so um go to gmail", "great"]))
    assert world.opened == ["Aside"], "\n".join(out)
    assert world.ran == [["/usr/bin/open", "https://mail.google.com/"]]
    assert big.calls == [] and not [c for c in small.calls if c.split()[0] in SK.FILLERS]
    dropped = [e["word"] for e in sess.trace.events if e["event"] == "word" and e.get("dropped")]
    assert dropped == ["ah", "great", "okay", "so", "um", "great"]
    # only before the command: the same words inside one stay; without a memory nothing is dropped
    assert sess.lead
    sess.word("open")
    sess.word("great")
    assert not sess.lead and [str(w) for w in sess.words] == ["open", "great"]
    sess.drop("test")
    SK.use(None)
    assert not SK.filler("ah")


def test_the_final_reading_corrects_the_step_that_is_not_finished(mem, world, tmp_path):
    """Owner's Mac, 2026-12-15: emitted "and play yeah play kind of by davis davis", finally read "and play a
    kind of blue by miles davis". What was acted on stays; the unfinished step starts again with the final words."""
    from fastcu.live.speech import END, REVISE, WORD, WordEvent
    from fastcu.live.session import _covered
    assert _covered([], "open my browser".split()) == 0
    assert _covered("open spotify".split(), "open spotify and play jazz".split()) == 2
    assert _covered("opens spot if i".split(), "open spotify and play jazz".split()) == 2
    assert _covered("go to g mail".split(), "go to gmail and open notes".split()) == 3

    class Source:
        def __init__(self, evs):
            self.evs = evs

        def events(self):
            yield from self.evs
    W = lambda s: [WordEvent(WORD, w) for w in s.split()]
    # nothing acted yet: the whole command is heard again in its final reading
    sess, out, (small, big) = session(world, tmp_path)
    sess.run(Source(W("book my browser") + [WordEvent(REVISE, "open my browser"), WordEvent(END)]))
    assert world.opened == ["Aside"], "\n".join(out)
    rev = [e for e in sess.trace.events if e["event"] == "revise"]
    assert rev == [dict(rev[0], heard="book my browser", final="open my browser", kept=0)]
    # the first step was acted on mid-sentence: it stays (not opened twice), only the rest is corrected
    world.opened.clear()
    sess, out, (small, big) = session(world, tmp_path)
    sess.run(Source(W("open my browser and go to g male") +
                    [WordEvent(REVISE, "open my browser and go to gmail"), WordEvent(END)]))
    assert world.opened == ["Aside"] and world.ran == [["/usr/bin/open", "https://mail.google.com/"]], "\n".join(out)
    assert [e["kept"] for e in sess.trace.events if e["event"] == "revise"] == [3]
    # the same reading: nothing starts again; fillers before the command are dropped again in the replay
    world.ran.clear()
    sess, out, (small, big) = session(world, tmp_path)
    sess.run(Source(W("go to gmail") + [WordEvent(REVISE, "go to gmail"), WordEvent(END)] +
                    W("ah grate go to g male") + [WordEvent(REVISE, "ah great go to gmail"), WordEvent(END)]))
    assert world.ran == [["/usr/bin/open", "https://mail.google.com/"]] * 2, "\n".join(out)
    assert len([e for e in sess.trace.events if e["event"] == "revise"]) == 1


def test_the_final_reading_does_not_undo_a_command_verb_that_was_heard_right(mem, world, tmp_path):
    """Owner's Mac, 2026-12-15: "click compose" was emitted, the final reading said "clock compose", the
    command was started again with it and nothing happened. A first word that is a command verb stays."""
    from fastcu.live.speech import END, REVISE, WORD, WordEvent

    class Source:
        def __init__(self, evs):
            self.evs = evs

        def events(self):
            yield from self.evs
    W = lambda s: [WordEvent(WORD, w) for w in s.split()]
    sess, out, _ = session(world, tmp_path)
    assert sess._keep_emitted("click compose".split(), "clock compose".split()) == ["click", "compose"]
    assert sess._keep_emitted("hey click compose".split(), "hey clock compose".split()) == ["hey", "click", "compose"]
    assert sess._keep_emitted("book my browser".split(), "open my browser".split()) == ["open", "my", "browser"]
    assert sess._keep_emitted("play kind of".split(), "play a kind of blue".split()) == "play a kind of blue".split()
    sess.run(Source(W("open my browser") + [WordEvent(REVISE, "oven my browser"), WordEvent(END)]))
    assert world.opened == ["Aside"], "\n".join(out)
    assert [e for e in sess.trace.events if e["event"] == "revise"] == []


def test_the_interface_writes_the_final_reading_over_the_words_on_the_line(mem, world, tmp_path):
    from fastcu.live.speech import END, REVISE, WORD, WordEvent
    from fastcu.ui.engine import Translator
    seen = []
    sess, out, _ = session(world, tmp_path, dry_run=True, observer=Translator(seen.append))

    class Source:
        def events(self):
            yield from [WordEvent(WORD, w) for w in "book my browser now please".split()]
            yield WordEvent(REVISE, "open my browser")
            yield WordEvent(END)
    sess.run(Source())
    words = [(e["i"], e["text"], e["revised"]) for e in seen if e["type"] == "word"]
    assert words == [(0, "book", False), (1, "my", False), (2, "browser", False), (3, "now", False),
                     (4, "please", False), (0, "open", True), (1, "my", True), (2, "browser", True),
                     (3, "", True), (4, "", True)]


def test_a_lone_and_at_the_end_is_no_command(mem, world, tmp_path):
    """Owner's Mac, 2026-12-15: "open spotify and", a pause: the "and" alone ended as "nothing on this screen
    does 'and'"."""
    sess, out, (small, big) = session(world, tmp_path)
    sess.run(LineSource(["open my browser and", "and then", "um so"]))
    assert world.opened == ["Aside"], "\n".join(out)
    ends = [e for e in sess.trace.events if e["event"] == "end"]
    assert [e.get("ignored") for e in ends] == ["only lead words", "only lead words", None]   # "um so": dropped before
    assert not [l for l in out if "nothing on this screen" in l or "not a command" in l]
    assert big.calls == []
