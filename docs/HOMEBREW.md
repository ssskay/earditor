# Distributing Earditor as a Homebrew cask

```bash
brew install --cask ssskay/earditor/earditor
```

That is the goal. Getting there takes a tap repo, the cask file below, and a
two-line bump after every release. **None of it lives in this repository** — a
tap is its own GitHub repo, and Homebrew looks it up by name.

Earditor is a good cask candidate: it ships a signed, notarized, stapled zip
containing a single `.app`, from a stable GitHub release URL. That is exactly the
shape `brew install --cask` expects.

## One-time: create the tap

A tap repo **must** be named `homebrew-<tap>`. Naming it `homebrew-earditor` makes
the tap `ssskay/earditor`.

1. Create an empty public repo `ssskay/homebrew-earditor` on GitHub.
2. Clone it, and add the cask below at `Casks/earditor.rb`.

   The official `homebrew/cask` repo shards casks by first letter
   (`Casks/e/earditor.rb`). A personal tap accepts either; use the flat
   `Casks/earditor.rb` unless you plan to submit upstream.
3. Commit and push.

Then, on any Mac:

```bash
brew tap ssskay/earditor
```

```bash
brew install --cask earditor
```

## The cask

`Casks/earditor.rb` — replace `version` and `sha256` with the real values for the
release you are publishing (see [Bumping](#bumping-after-a-release)):

```ruby
cask "earditor" do
  version "1.1.0"
  sha256 "0000000000000000000000000000000000000000000000000000000000000000"

  url "https://github.com/ssskay/earditor/releases/download/v#{version}/Earditor-macOS.zip"
  name "Earditor"
  desc "Evidence-based music metadata review"
  homepage "https://github.com/ssskay/earditor"

  livecheck do
    url :url
    strategy :github_latest
  end

  # Matches LSMinimumSystemVersion in packaging/setup_app.py.
  depends_on macos: ">= :monterey"

  app "Earditor.app"

  # Earditor keeps config.json, earditor.db, and the update-check cache in
  # Application Support so an upgrade replaces only the app. `brew uninstall`
  # deliberately leaves all of that alone; `--zap` is what clears it.
  zap trash: [
    "~/Library/Application Support/Earditor",
    "~/Library/Caches/me.sarakay.earditor",
    "~/Library/Preferences/me.sarakay.earditor.plist",
    "~/Library/Saved Application State/me.sarakay.earditor.savedState",
  ]
end
```

Notes on the stanzas that are easy to get wrong:

- **No `verified:` on `url`.** Homebrew only requires it when the download host
  differs from `homepage`. Both are `github.com/ssskay/earditor`, so adding it
  would be noise.
- **`app "Earditor.app"`, not a path.** `packaging/release_macos.sh` builds the zip
  with `ditto -c -k --keepParent`, so `Earditor.app` sits at the archive root.
- **No `auto_updates true`.** Earditor's update check *notifies*; it never replaces
  itself. Claiming otherwise would make `brew upgrade` skip the cask, and users
  would sit on an old version forever.
- **`zap`, not `uninstall`.** Someone who reinstalls should get their review
  history back — losing an audited library to a routine uninstall is not a
  trade-off worth making.

## Bumping after a release

The cask can only be bumped **after** the release is published: the sha256 is of
the notarized zip, which does not exist until `make_release.sh` has finished. This
is the last step of the ritual in [RELEASING.md](RELEASING.md).

Compute the sha256 from the local artifact:

```bash
shasum -a 256 dist/release/Earditor-macOS.zip | cut -d' ' -f1
```

Or straight from the published release, which also proves the upload is intact:

```bash
curl -sL https://github.com/ssskay/earditor/releases/download/v1.1.0/Earditor-macOS.zip | shasum -a 256
```

Edit `version` and `sha256` in the tap, then commit:

```bash
git commit -am "earditor 1.1.0" && git push
```

## Verifying the cask before anyone else does

From inside the tap repo:

```bash
brew audit --cask --online --new earditor
```

```bash
brew install --cask --force earditor && brew uninstall --cask earditor
```

`brew audit --online` is the one that catches a wrong sha256 or a 404 URL — the two
failures that turn a release into a support thread.

## Homebrew and the update banner

A cask-installed copy still shows Earditor's own update banner, and its link goes to
the GitHub release page rather than to Homebrew. That is acceptable — the release
page is correct for everyone — but the right command for a cask user is:

```bash
brew upgrade --cask earditor
```

If a bump ever lags a release badly, that mismatch is what users hit. Bumping the
cask in the same sitting as the release is what keeps the two honest.

## Submitting to homebrew/cask upstream

Not yet. `homebrew/cask` wants a project with meaningful usage and a stable release
history before accepting it, and a personal tap costs users exactly one extra
`brew tap`. Revisit once Earditor has a few released versions and real installs.
