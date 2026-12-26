// Command go-structs is a small specprism IR reader written in Go.
//
// It reads Go struct types from one source file and writes a specprism IR
// tree (the same YAML shape `specprism extract` writes) to stdout, so it can
// be fed back in through the `ir` extractor. See README.md in this folder.
//
// Usage:
//
//  go run . demo/models.go > build/go.ir.yaml
//
// Only the standard library is used. Struct fields become properties, using
// the json tag name when present; a field without `omitempty` is required.
package main

import (
  "fmt"
  "go/ast"
  "go/parser"
  "go/token"
  "os"
  "reflect"
  "sort"
  "strings"
)

type field struct {
  name     string
  typ      string
  required bool
}

type schema struct {
  name   string
  fields []field
}

func main() {
  if len(os.Args) != 2 {
    fmt.Fprintln(os.Stderr, "usage: go run . <models.go>")
    os.Exit(2)
  }
  schemas, err := readSchemas(os.Args[1])
  if err != nil {
    fmt.Fprintln(os.Stderr, err)
    os.Exit(1)
  }
  writeIR(schemas)
}

func readSchemas(path string) ([]schema, error) {
  file, err := parser.ParseFile(token.NewFileSet(), path, nil, 0)
  if err != nil {
    return nil, err
  }
  var schemas []schema
  for _, decl := range file.Decls {
    gen, ok := decl.(*ast.GenDecl)
    if !ok || gen.Tok != token.TYPE {
      continue
    }
    for _, spec := range gen.Specs {
      typeSpec := spec.(*ast.TypeSpec)
      structType, ok := typeSpec.Type.(*ast.StructType)
      if !ok {
        continue
      }
      s := schema{name: typeSpec.Name.Name}
      for _, f := range structType.Fields.List {
        if len(f.Names) == 0 {
          continue // embedded field: not modelled in this example
        }
        name, required := jsonName(f)
        if name == "-" {
          continue
        }
        s.fields = append(s.fields, field{
          name:     name,
          typ:      vocabularyType(f.Type),
          required: required,
        })
      }
      sort.Slice(s.fields, func(i, j int) bool { return s.fields[i].name < s.fields[j].name })
      schemas = append(schemas, s)
    }
  }
  sort.Slice(schemas, func(i, j int) bool { return schemas[i].name < schemas[j].name })
  return schemas, nil
}

func jsonName(f *ast.Field) (string, bool) {
  fallback := strings.ToLower(f.Names[0].Name[:1]) + f.Names[0].Name[1:]
  if f.Tag == nil {
    return fallback, true
  }
  tag := reflect.StructTag(strings.Trim(f.Tag.Value, "`")).Get("json")
  if tag == "" {
    return fallback, true
  }
  parts := strings.Split(tag, ",")
  name := parts[0]
  if name == "" {
    name = fallback
  }
  required := true
  for _, option := range parts[1:] {
    if option == "omitempty" {
      required = false
    }
  }
  return name, required
}

// vocabularyType maps a Go type onto the shared IR vocabulary, so a Go
// property can be compared with an OpenAPI property of the same name.
func vocabularyType(expr ast.Expr) string {
  switch t := expr.(type) {
  case *ast.Ident:
    switch t.Name {
    case "string":
      return "string"
    case "bool":
      return "boolean"
    case "int", "int8", "int16", "int32", "int64",
      "uint", "uint8", "uint16", "uint32", "uint64":
      return "integer"
    case "float32", "float64":
      return "number"
    default:
      return t.Name
    }
  case *ast.StarExpr:
    return vocabularyType(t.X)
  case *ast.ArrayType:
    return "array"
  case *ast.SelectorExpr:
    if pkg, ok := t.X.(*ast.Ident); ok && pkg.Name == "time" && t.Sel.Name == "Time" {
      return "string"
    }
    return t.Sel.Name
  default:
    return "object"
  }
}

func writeIR(schemas []schema) {
  fmt.Println("$specprism:")
  fmt.Println("  ir: 1")
  fmt.Println("  extractor: go-structs")
  fmt.Println("go:")
  fmt.Println("  kind: go.namespace")
  fmt.Println("  children:")
  fmt.Println("    schemas:")
  fmt.Println("      kind: group")
  fmt.Println("      children:")
  for _, s := range schemas {
    fmt.Printf("        %s:\n", s.name)
    fmt.Println("          kind: go.schema")
    fmt.Println("          attrs:")
    var required []string
    for _, f := range s.fields {
      if f.required {
        required = append(required, f.name)
      }
    }
    if len(required) > 0 {
      fmt.Printf("            required: [%s]\n", strings.Join(required, ", "))
    }
    fmt.Println("            type: object")
    fmt.Println("          children:")
    for _, f := range s.fields {
      fmt.Printf("            %s:\n", f.name)
      fmt.Println("              kind: go.property")
      fmt.Println("              attrs:")
      fmt.Printf("                type: %s\n", f.typ)
    }
  }
}
