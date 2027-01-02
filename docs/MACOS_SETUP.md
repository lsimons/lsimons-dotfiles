# macOS setup

macOS only ships Python 3.9 in the Command Line Tools, so install
Homebrew and a current Python first:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
brew install python
```

That is Homebrew's documented one-liner, for a Mac with no Python new
enough to run the installer. When the installer itself has to install
Homebrew, it runs a pinned, hash-checked copy of the same script instead
(see [Pinned downloads](PINNED_DOWNLOADS.md)).

Then run the [install steps](../README.md#install). Desktop apps (Ghostty, Zed, Vivaldi, fonts,
the 1Password app) install as Homebrew casks; the `dock/`, `terminal/`,
`swiftdialog/` and `timeout/` topics are macOS-only.
