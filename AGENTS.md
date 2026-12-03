# Instructions for coding agents

## If you are working in an organisation's copy of Lens

Many teams run their own copy of GroundWork Lens with their own changes, and take
updates from upstream (https://github.com/Hemanthkaruturi/Groundwork-Lens).
Before you change this copy or update it from upstream, read
[docs/customizing-and-upgrading.md](docs/customizing-and-upgrading.md) and follow it.
In short:

- Put the organisation's changes in `lens_custom/` (an extension), not in upstream files.
- If an upstream file must change, keep the edit small, wrap it in `CUSTOM(<id>)`
  markers, and record it in `CUSTOMIZATIONS.md`.
- Never edit `engine/`, never add Lens database migrations, never rename upstream files,
  never reformat upstream code.
- Take updates with `git merge` on a branch, never rebase or squash; follow section 6
  of the guide, and ask a person where it says **Ask**.

## Working on Lens itself

See [CONTRIBUTING.md](CONTRIBUTING.md). Run the tests with
`python -m unittest discover -s tests -t .`.
