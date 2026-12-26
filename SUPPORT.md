# Support

Thanks for using specprism. This guide explains where to look first and what to include when you need help.

## Before opening an issue

1. Check the README, TUTORIAL.md and the docs directory.
2. Confirm the input is a valid OpenAPI 3.x document.
3. Reduce the problem to the smallest pair of specifications that still shows the unexpected diff, or the smallest single specification for a normalisation problem.
4. Try the same input through the command line tool and, if relevant, the GitHub Action, to check whether the problem is specific to one entry point.
5. Search existing issues for the same path, schema shape or error message.

## Reporting a problem

Open a GitHub issue and include:

- The specprism version, or the commit if you installed it from source.
- Your Python version and operating system.
- The exact command you ran, or the relevant GitHub Action configuration.
- Small before and after OpenAPI documents that reproduce the problem.
- The diff or error you received, and the result you expected.

Please remove private API details, tokens, internal host names and customer data from specifications before posting them. Renaming paths and schemas is fine as long as the problem still reproduces.

## Feature requests

Open a GitHub issue and describe the OpenAPI change you need to review, how specprism reports it today, and how the proposed output would help reviewers.

## Security reports

Do not report security vulnerabilities in a public issue. Follow the instructions in SECURITY.md instead.

## Contributing

If you would like to fix a problem or improve the documentation, see CONTRIBUTING.md.
