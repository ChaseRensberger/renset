import React, { useEffect, useState } from "react";
import {
  ArrowCounterClockwiseIcon,
  ArrowUpIcon,
  DownloadSimpleIcon,
  GithubLogoIcon,
  TextItalicIcon,
} from "@phosphor-icons/react";
import { fetchLatestRelease, latestRelease, repository } from "./release.js";
import { Button, buttonVariants } from "#components/core/button";
import { ToggleGroup, ToggleGroupItem } from "#components/core/toggle-group";
import { Toggle } from "#components/core/toggle";
import { Textarea } from "#components/core/textarea";
import {
  TypographyH1,
  TypographyH2,
  TypographyMuted,
  TypographyP,
} from "#components/core/typography";
import {
  Slider,
  SliderLabel,
  SliderValue,
  SliderControl,
  SliderTrack,
  SliderIndicator,
  SliderThumb,
} from "#components/core/slider";

function Choices({ label, items, value, change }) {
  return (
    <ToggleGroup
      aria-label={label}
      value={[value]}
      onValueChange={([next]) => next && change(next)}
    >
      {items.map((item) => (
        <ToggleGroupItem key={item} value={item}>
          {item}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}

function Range({ label, value, change, unit, ...props }) {
  return (
    <Slider className="min-w-32 flex-1" value={value} onValueChange={change} {...props}>
      <div className="flex justify-between">
        <SliderLabel>{label}</SliderLabel>
        <SliderValue className="tabular-nums">{() => `${value}${unit ?? ""}`}</SliderValue>
      </div>
      <SliderControl className="h-6">
        <SliderTrack>
          <SliderIndicator />
          <SliderThumb className="focus-within:outline-2 focus-within:outline-solid focus-within:outline-offset-2 focus-within:outline-ring" />
        </SliderTrack>
      </SliderControl>
    </Slider>
  );
}

function Header() {
  return (
    <header className="flex items-center justify-between border-b py-3">
      <a
        href="https://rensberger.xyz/"
        className="inline-flex min-h-11 items-center font-semibold tracking-widest hover:text-link"
      >
        RENSBERGER
      </a>
      <a
        href={repository}
        target="_blank"
        rel="noopener noreferrer"
        className={buttonVariants({
          variant: "outline",
          className: "max-lg:min-h-11 pointer-coarse:min-h-11",
        })}
      >
        <GithubLogoIcon data-icon="inline-start" aria-hidden />
        GitHub
      </a>
    </header>
  );
}

const guides = {
  Serif: [670, 470, 0, -244],
  Sans: [700, 500, 0, -212],
  Mono: [690, 520, 0, -220],
};
const labels = ["Cap height", "x-height", "Baseline", "Descender"];

function Specimen({ release, downloads }) {
  const [face, setFace] = useState("Serif");
  return (
    <section
      className="flex flex-col items-center gap-6 py-8 sm:gap-8 sm:py-12"
      aria-label="Type specimen"
    >
      <div className="relative w-full overflow-clip sm:overflow-visible">
        {guides[face].map((value, i) => (
          <div
            key={labels[i]}
            className={`absolute hidden w-full -translate-y-full justify-between border-b pb-1 text-xs tabular-nums md:flex ${value === 0 ? "border-primary text-link" : "border-dashed text-muted-foreground"}`}
            style={{ top: `${(820 - value) / 11.4}%` }}
          >
            <span>{labels[i]}</span>
            <span>{value < 0 ? `−${-value}` : value}</span>
          </div>
        ))}
        <TypographyH1 className="relative mx-[-16%] sm:mx-0">
          <svg
            className="w-full fill-current"
            viewBox="-3000 -820 6000 1140"
            aria-label="Renset"
            role="img"
          >
            <text
              x="0"
              y="0"
              textAnchor="middle"
              fontFamily={`Renset${face}`}
              fontSize="1000"
              fontWeight="400"
              letterSpacing="-38"
              style={{ fontVariationSettings: '"opsz" 60' }}
            >
              Renset
            </text>
          </svg>
        </TypographyH1>
      </div>
      <Choices label="Specimen family" items={Object.keys(guides)} value={face} change={setFace} />
      <div className="flex w-full flex-col justify-between gap-6 md:flex-row md:items-center">
        <TypographyP className="max-w-[60ch]">
          Renset is an open-source type family. Sans for interfaces, Serif for long reads, and Mono
          for code. Mono Nerd adds over 10,000 icons for your terminal.
        </TypographyP>
        <div className="grid shrink-0 gap-2 text-center">
          <a
            className={buttonVariants({ size: "lg", className: "min-h-11" })}
            href={`${downloads}/Renset.zip`}
            download
          >
            <DownloadSimpleIcon aria-hidden />
            Download Renset
          </a>
          <TypographyMuted>
            <a
              className="text-link underline underline-offset-4"
              href={release?.url ?? latestRelease}
            >
              {release?.tag ?? "Latest release"}
            </a>{" "}
            · TTF &amp; WOFF2
          </TypographyMuted>
        </div>
      </div>
    </section>
  );
}

const initial = "Pack my box with five dozen liquor jugs.";
const examples = {
  Sans: initial,
  Serif: initial,
  Mono: "const greet = (id) => `Hello, ${id}!`;",
  Nerd: "\uf07b ~/renset  \uf126 main\n\uf120 bun run build",
};
const families = {
  Sans: "RensetSans",
  Serif: "RensetSerif",
  Mono: "RensetMono",
  Nerd: "RensetMonoNerd",
};
function Tester({ downloads }) {
  const [face, setFace] = useState("Sans");
  const [weight, setWeight] = useState(400);
  const [size, setSize] = useState(48);
  const [italic, setItalic] = useState(false);
  const [text, setText] = useState(initial);
  const mono = face === "Mono" || face === "Nerd";
  function select(next) {
    if (text === examples[face]) setText(examples[next]);
    if (next === "Mono" || next === "Nerd")
      setWeight(Math.min(700, Math.max(400, Math.round(weight / 100) * 100)));
    setFace(next);
  }
  function reset() {
    setFace("Sans");
    setWeight(400);
    setSize(48);
    setItalic(false);
    setText(initial);
  }
  return (
    <section className="grid gap-6 py-8" aria-labelledby="try">
      <TypographyH2 id="try">Try it</TypographyH2>
      <div className="flex flex-wrap items-center gap-4 sm:gap-6">
        <Choices label="Tester family" items={Object.keys(families)} value={face} change={select} />
        <Range label="Size" value={size} change={setSize} min={12} max={120} unit=" px" />
        <Range
          label="Weight"
          value={weight}
          change={setWeight}
          min={mono ? 400 : 300}
          max={mono ? 700 : 900}
          step={mono ? 100 : 1}
        />
        <div className="flex gap-2">
          <Toggle size="icon" aria-label="Italic" pressed={italic} onPressedChange={setItalic}>
            <TextItalicIcon aria-hidden />
          </Toggle>
          <Button variant="ghost" size="icon" aria-label="Reset tester" onClick={reset}>
            <ArrowCounterClockwiseIcon aria-hidden />
          </Button>
        </div>
      </div>
      <Textarea
        aria-label="Try Renset"
        className="max-h-[65dvh] min-h-[3em] p-4"
        rows={2}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="Type something…"
        spellCheck={false}
        style={{
          fontFamily: families[face],
          fontWeight: weight,
          fontSize: size,
          lineHeight: 1.35,
          fontStyle: italic ? "italic" : "normal",
        }}
      />
      <div className="flex flex-wrap gap-2">
        {["Mono", "Mono Nerd"].map((name) => (
          <a
            className={buttonVariants({ variant: "outline", className: "pointer-coarse:min-h-11" })}
            key={name}
            href={`${downloads}/Renset${name.replace(" ", "")}.zip`}
            download
          >
            <DownloadSimpleIcon aria-hidden />
            Download {name}
          </a>
        ))}
      </div>
    </section>
  );
}

function Reading() {
  const [face, setFace] = useState("Serif");
  const [size, setSize] = useState(20);
  const [leading, setLeading] = useState(1.6);
  return (
    <section
      id="reading"
      aria-labelledby="read"
      className="grid gap-6 py-8 lg:grid-cols-[14rem_1fr] lg:gap-12"
    >
      <div className="flex flex-col gap-4">
        <TypographyH2 id="read">Reading</TypographyH2>
        <Choices label="Reading family" items={["Serif", "Sans"]} value={face} change={setFace} />
        <Range label="Reading size" min={14} max={28} unit=" px" value={size} change={setSize} />
        <Range
          label="Line height"
          min={1.2}
          max={2}
          step={0.05}
          value={leading}
          change={setLeading}
        />
      </div>
      <article
        className="grid max-w-[65ch] content-start gap-4"
        style={{ fontFamily: families[face], fontSize: size, lineHeight: leading }}
      >
        <p>
          Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt
          ut labore et dolore magna aliqua. Ut enim ad minim veniam, quis nostrud exercitation
          ullamco laboris nisi ut aliquip ex ea commodo consequat.
        </p>
        <p>
          Duis aute irure dolor in reprehenderit in voluptate velit esse cillum dolore eu fugiat
          nulla pariatur. <em>Excepteur sint occaecat cupidatat non proident</em>, sunt in culpa qui
          officia deserunt mollit anim id est laborum.
        </p>
      </article>
    </section>
  );
}

const sets = {
  Letters: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
  Numbers: "0123456789½¼¾¹²³+−×÷=<>%$€£¥¢",
  Punctuation: ".,;:!?¡¿…‘’“”()[]{}|/\\–—-_@#&*",
  Accents: "ÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÑÒÓÔÕÖØŒÙÚÛÜÝŸßàáâãäåæçèéêëìíîïñòóôõöøœùúûüýÿ",
  Icons:
    "\uf07b\uf126\uf120\uf09b\uf121\ue795\uf013\uf15c\uf418\uf489\uf0c7\uf1d3\uf17c\uf188\uf0e7\uf0c9\uf002\uf023\uf085\uf135\uf0f3\uf1c0\uf0c2\uf0ad\uf017\ue0b0",
};

function Characters() {
  const [set, setSet] = useState("Letters");
  const [face, setFace] = useState("Serif");
  const [glyph, setGlyph] = useState("g");
  return (
    <section className="grid gap-4 py-8" aria-labelledby="characters">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <TypographyH2 id="characters">Characters</TypographyH2>
        <Choices
          label="Character family"
          items={Object.keys(families)}
          value={face}
          change={(next) => {
            if (set === "Icons" && next !== "Nerd") {
              setSet("Letters");
              setGlyph("g");
            }
            setFace(next);
          }}
        />
      </div>
      <Choices
        label="Character set"
        items={Object.keys(sets)}
        value={set}
        change={(name) => {
          setSet(name);
          if (name === "Icons") setFace("Nerd");
          setGlyph(sets[name][0]);
        }}
      />
      <div className="grid gap-4 md:grid-cols-[1fr_3fr]" style={{ fontFamily: families[face] }}>
        <div
          className="grid place-content-center gap-2 rounded-md bg-muted p-4 text-center"
          aria-live="polite"
        >
          <div className="text-8xl leading-tight lg:text-9xl">{glyph}</div>
          <TypographyMuted className="font-mono tabular-nums">
            U+{glyph.codePointAt(0).toString(16).toUpperCase().padStart(4, "0")}
          </TypographyMuted>
        </div>
        <ToggleGroup
          aria-label="Glyph"
          value={[glyph]}
          onValueChange={([next]) => next && setGlyph(next)}
          className="grid grid-cols-[repeat(auto-fit,minmax(44px,1fr))] content-start gap-1 lg:grid-cols-13"
        >
          {[...sets[set]].map((char) => (
            <ToggleGroupItem className="h-12 p-0 text-2xl font-normal" key={char} value={char}>
              {char}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      </div>
    </section>
  );
}

export default function Home() {
  const [release, setRelease] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    fetchLatestRelease(controller.signal).then((result) => {
      if (!controller.signal.aborted) setRelease(result);
    });
    return () => controller.abort();
  }, []);
  const downloads =
    release?.downloads ?? (import.meta.env.DEV ? "/fonts" : `${latestRelease}/download`);
  return (
    <div className="mx-auto max-w-6xl px-4 sm:px-8">
      <Header />
      <main className="divide-y">
        <Specimen release={release} downloads={downloads} />
        <Tester downloads={downloads} />
        <Reading />
        <Characters />
      </main>
      <footer className="flex flex-wrap items-center justify-between gap-2 border-t py-4 text-muted-foreground">
        <span>
          Renset by{" "}
          <a
            href="https://rensberger.xyz/"
            className="inline-flex min-h-11 items-center text-link underline underline-offset-4"
          >
            Rensberger
          </a>
        </span>
        <a
          className={buttonVariants({ variant: "link", className: "pointer-coarse:min-h-11" })}
          href="#root"
        >
          Back to top <ArrowUpIcon aria-hidden />
        </a>
      </footer>
    </div>
  );
}
