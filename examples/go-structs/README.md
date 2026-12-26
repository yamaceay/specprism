# Go structs reader example

An IR reader in another language: `main.go` is a small Go program that reads
Go struct types and writes a specprism IR tree. It uses only the Go standard
library, so there is nothing to install beyond Go itself.

## Run it

```sh
cd examples/go-structs
mkdir -p build
go run . demo/models.go > build/go.ir.yaml
specprism check --config specprism.yaml
```

`specprism.yaml` feeds the generated file back in through the built-in `ir`
extractor under the `go` namespace, which is the same route a project would
use for a tree written by its own script in any language.

## What it emits

For each struct type in `demo/models.go` the reader emits a `go.schema` node
under `go/schemas`, with one `go.property` child per field. Property names
come from the `json` tag, a field without `omitempty` is listed in the
schema `required` attribute, and Go types are mapped onto the shared IR
vocabulary (`int64` becomes `integer`, `bool` becomes `boolean`,
`time.Time` becomes `string`, and so on). Schemas and fields are sorted, so
the output is stable between runs.

## Limits of this example

Embedded fields are skipped, nested structs are named rather than expanded,
and only one input file is read. It is meant as a starting point for a real
reader, not a complete Go extractor.
