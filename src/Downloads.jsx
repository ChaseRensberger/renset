import React, { useRef, useState } from "react";
import {
  CaretDownIcon,
  CheckIcon,
  CopyIcon,
  DownloadSimpleIcon,
  TerminalWindowIcon,
} from "@phosphor-icons/react";
import { Button, buttonVariants } from "#components/core/button";
import { ButtonGroup } from "#components/core/button-group";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "#components/core/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "#components/core/dropdown-menu";
import { NativeSelect } from "#components/core/native-select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "#components/core/tabs";
import { TypographyMuted } from "#components/core/typography";
import { cn } from "#lib/utils";
import { availablePackages, latestRelease } from "./release.js";

function Command({ text, label }) {
  const [status, setStatus] = useState("");
  const code = useRef(null);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setStatus("Copied");
    } catch {
      window.getSelection()?.selectAllChildren(code.current);
      setStatus("Select and copy the command manually.");
    }
  }
  return (
    <div className="grid gap-1">
      <div className="flex items-start gap-2 rounded-md border bg-background p-2">
        <code
          ref={code}
          className="min-w-0 flex-1 p-1 text-xs leading-5 break-all whitespace-pre-wrap select-all"
        >
          {text}
        </code>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={`Copy ${label}`}
          onClick={copy}
          onBlur={() => setStatus("")}
        >
          {status === "Copied" ? <CheckIcon aria-hidden /> : <CopyIcon aria-hidden />}
        </Button>
      </div>
      <output className={status === "Copied" ? "sr-only" : "text-xs"}>{status}</output>
    </div>
  );
}

function Terminal({ items, downloads, version }) {
  const [file, setFile] = useState(items[0].file);
  const selected = items.find((item) => item.file === file) ?? items[0];
  const url = `${downloads}/${selected.file}`;
  return (
    <>
      <DialogHeader>
        <DialogTitle>Terminal download</DialogTitle>
        <DialogDescription>{version} · Save a ZIP in the current directory.</DialogDescription>
      </DialogHeader>
      <label className="grid gap-1.5">
        Package
        <NativeSelect value={selected.file} onChange={(event) => setFile(event.target.value)}>
          {items.map(({ file, label, size }) => (
            <option key={file} value={file}>
              {label}
              {size && ` · ${size}`}
            </option>
          ))}
        </NativeSelect>
      </label>
      <Tabs defaultValue="curl">
        <TabsList aria-label="Download tool">
          <TabsTrigger value="curl">curl</TabsTrigger>
          <TabsTrigger value="wget">wget</TabsTrigger>
        </TabsList>
        {["curl", "wget"].map((tool) => (
          <TabsContent key={tool} value={tool}>
            <Command
              key={url}
              label="download command"
              text={`${tool === "curl" ? "curl -fLO" : "wget"} ${url}`}
            />
          </TabsContent>
        ))}
      </Tabs>
      {selected.hash && (
        <div className="grid gap-1.5">
          Verify SHA-256
          <Command
            key={url}
            label="verification command"
            text={`echo '${selected.hash}  ${selected.file}' | if command -v sha256sum >/dev/null; then sha256sum -c -; else shasum -a 256 -c -; fi`}
          />
        </div>
      )}
    </>
  );
}

export default function Downloads({ release }) {
  const [open, setOpen] = useState(false);
  const trigger = useRef(null);
  const local = import.meta.env.LOCAL_ARCHIVES;
  const items = availablePackages(local ?? release?.assets);
  const downloads =
    release?.downloads ??
    (import.meta.env.DEV ? `${window.location.origin}/fonts` : `${latestRelease}/download`);
  const version = local ? "Local preview" : (release?.tag ?? "Latest release");
  return (
    <div className="grid shrink-0 gap-2 text-center">
      <ButtonGroup aria-label="Font downloads">
        <a
          className={cn(buttonVariants({ size: "lg" }), "min-h-11 flex-1")}
          href={`${downloads}/Renset.zip`}
          download
        >
          <DownloadSimpleIcon aria-hidden />
          Download Renset
        </a>
        <DropdownMenu>
          <DropdownMenuTrigger
            ref={trigger}
            aria-label="More download options"
            render={<Button size="icon-lg" className="size-11 border-l-primary-foreground/40" />}
          >
            <CaretDownIcon aria-hidden />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-72">
            {items.map(({ file, label, size }) => (
              <React.Fragment key={file}>
                {file === "RensetWeb.zip" && <DropdownMenuSeparator />}
                <DropdownMenuItem
                  className="min-h-10 justify-between px-3 pointer-coarse:min-h-11"
                  render={
                    <a
                      aria-label={size ? `${label}, ${size}` : label}
                      href={`${downloads}/${file}`}
                      download
                    />
                  }
                >
                  {label}
                  {size && (
                    <span className="text-xs text-muted-foreground tabular-nums">{size}</span>
                  )}
                </DropdownMenuItem>
                {file === "Renset.zip" && <DropdownMenuSeparator />}
              </React.Fragment>
            ))}
            <DropdownMenuSeparator />
            <DropdownMenuItem
              className="min-h-10 gap-2 px-3 pointer-coarse:min-h-11"
              onClick={() => setOpen(true)}
            >
              <TerminalWindowIcon aria-hidden /> Terminal download
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </ButtonGroup>
      <TypographyMuted>
        {local ? (
          version
        ) : (
          <a
            className="text-link underline underline-offset-4"
            href={release?.url ?? latestRelease}
          >
            {version}
          </a>
        )}{" "}
        · TTF &amp; WOFF2
      </TypographyMuted>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent finalFocus={trigger} className="grid-cols-1 gap-4">
          <Terminal items={items} downloads={downloads} version={version} />
        </DialogContent>
      </Dialog>
    </div>
  );
}
