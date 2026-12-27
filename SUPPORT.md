# Support

Help for specprism happens in public, on GitHub, so that every answer also
helps the next person with the same question.

## Find the answer

- The [documentation](https://yamaceay.github.io/specprism/) covers the
  tutorial, running specprism in CI, and reading your own code.
- [TROUBLESHOOTING.md](TROUBLESHOOTING.md) covers the most common failures.
- [`examples/`](examples/README.md) holds small projects you can run and
  change.
- [Issues](https://github.com/yamaceay/specprism/issues?q=is%3Aissue), open
  and closed, may already answer it.

## See what specprism sees

Most surprises come from how a file was read, not from how it was compared.
`specprism extract` prints the tree specprism compares, and `specprism show`
prints one node of it. If the tree already looks wrong, say so in your
report: it narrows the problem to one reader.

## Ask, report or suggest

[Open an issue](https://github.com/yamaceay/specprism/issues/new/choose) and
pick the form that fits:

- **Bug report:** the version, the command, and the smallest input that
  shows the problem. A few lines that reproduce it beat a whole spec.
- **Idea or request:** describe your setup and the need before a solution.
  Many needs are met by configuration or know-how, or by a reader of your
  own.
- **Question:** a blank issue is fine.

Remove private details (hosts, tokens, customer data) from anything you
paste. Renamed paths and schemas are fine as long as the problem remains.

## Security

Report vulnerabilities privately, never in an issue: see
[SECURITY.md](SECURITY.md).

## Contribute

Fixes and improvements are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).
Issues labeled `good first issue` are a good place to start.
