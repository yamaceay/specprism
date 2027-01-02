# Any framework: check the spec your code produces

specprism reads OpenAPI 3 and Swagger 2.0 documents. Most web frameworks
can write one from the code, so you do not need a specprism reader for your
language: let the framework export the spec, and specprism checks it.

```bash
# the export is the spec: breaking changes against main
specprism init --export "<your export command>" --output build/openapi.json
specprism check --base origin/main --export "<your export command>"

# with a committed spec: also report where the spec and the code disagree
specprism init --export "<your export command>" --output build/openapi.json --spec openapi.yaml
specprism check --export "<your export command>"
```

`init --export` writes `specprism.yaml` (and, with `--spec`, the drift checks
in `knowhow/drift.knowhow.yaml`, the same ones `init --fastapi` writes). The
command itself is never stored in `specprism.yaml`: specprism runs only a
command you pass with `--export` ([ADR 0009](adr/0009-export-commands.md)).
`--export` runs it in the working tree and, for a git `--base`, in a
temporary checkout, so the export does not need to be committed. In CI, put
the same command in the Action's `export:` input ([CI](ci.md)).

Keep the export's output out of git (`build/` in `.gitignore`), unless it is
the committed spec itself. An ignored folder is in neither a fresh clone nor
the checkout of the base, so specprism makes the folder of each source's
`path` before it runs the command.

The drf-spectacular, Django Ninja, Litestar, NestJS and TypeSpec commands
below were run end to end and read by specprism; the flask-smorest,
springdoc, ASP.NET Core, swag and utoipa ones follow those projects' own
documentation.

## Python

| framework | export command | writes |
|---|---|---|
| FastAPI | `specprism init --fastapi app.main:app` writes the script for you | `build/openapi.json` |
| Django REST framework + drf-spectacular | `python manage.py spectacular --file build/openapi.yaml --validate` | OpenAPI 3.0 |
| Django Ninja | `python manage.py export_openapi_schema --api myproject.api.api --output build/openapi.json` | OpenAPI 3.1 |
| Litestar | `litestar --app app:app schema openapi --output build/openapi.json` | OpenAPI 3.1 |
| Flask + flask-smorest | `flask openapi write --format=json build/openapi.json` | OpenAPI 3 |

`--api` for Django Ninja is the import path of your `NinjaAPI` object.
drf-spectacular's `--fail-on-warn` also fails the export on schema warnings.

## Java and Kotlin: Spring Boot with springdoc

Add the [springdoc Gradle plugin](https://github.com/springdoc/springdoc-openapi-gradle-plugin)
(`id("org.springdoc.openapi-gradle-plugin")`). Its `generateOpenApiDocs`
task starts the application, downloads `/v3/api-docs` and writes
`build/openapi.json`:

```bash
specprism init --export "./gradlew generateOpenApiDocs" --output build/openapi.json
```

The application must be able to start in CI (a test profile with an
in-memory database, for example). Maven users can use
`springdoc-openapi-maven-plugin`, which does the same during the
`integration-test` phase.

## C#: ASP.NET Core

From .NET 9, add the `Microsoft.Extensions.ApiDescription.Server` package:
`dotnet build` then writes the OpenAPI document, named after the project
file. Set where it goes in the project file:

```xml
<PropertyGroup>
  <OpenApiDocumentsDirectory>build</OpenApiDocumentsDirectory>
</PropertyGroup>
```

```bash
specprism init --export "dotnet build" --output MyApi/build/MyApi.json
```

The directory is relative to the project file.

## TypeScript: NestJS

`@nestjs/swagger` builds the document from a running application object,
without listening on a port. A script such as `src/export-openapi.ts`:

```ts
import { writeFileSync } from 'fs';
import { NestFactory } from '@nestjs/core';
import { DocumentBuilder, SwaggerModule } from '@nestjs/swagger';
import { AppModule } from './app.module';

async function main() {
  const app = await NestFactory.create(AppModule, { logger: false });
  const config = new DocumentBuilder().setTitle('My API').setVersion('1.0').build();
  writeFileSync(process.argv[2], JSON.stringify(SwaggerModule.createDocument(app, config), null, 2));
  await app.close();
}
main();
```

Run it from the project's own build, so decorator metadata (which
`@nestjs/swagger` reads for types) is emitted:

```bash
specprism init --export "npm run build && node dist/export-openapi.js build/openapi.json" --output build/openapi.json
```

## Go: swag

[swag](https://github.com/swaggo/swag) reads the annotations in your Go code
and writes Swagger 2.0, which specprism reads as its OpenAPI 3.0 equivalent:

```bash
specprism init --export "swag init --outputTypes json" --output docs/swagger.json
```

Comparing a swag export with a committed OpenAPI 3 spec works too: a 2.0
document and its 3.0 conversion read as the same tree.

## Rust: utoipa

utoipa derives the document from your types (`#[derive(OpenApi)]`). Add a
small binary, `src/bin/export_openapi.rs`, that prints it:

```rust
use utoipa::OpenApi;

fn main() {
    println!("{}", my_api::ApiDoc::openapi().to_pretty_json().unwrap());
}
```

```bash
specprism init --export "mkdir -p build && cargo run -q --bin export_openapi > build/openapi.json" --output build/openapi.json
```

## Design first: TypeSpec

With [TypeSpec](https://typespec.io), the spec is compiled from `.tsp`
files, so check what the compiler writes:

```bash
specprism init --export "npx tsp compile . --emit @typespec/openapi3" \
    --output tsp-output/@typespec/openapi3/openapi.yaml
```

## Other frameworks

Any command that writes an OpenAPI 3.x or Swagger 2.0 file works the same
way. If your framework only serves the spec over HTTP, start the app in the
command and fetch it, for example
`./run-app & sleep 5 && curl -fsS localhost:8080/openapi.json -o build/openapi.json`.
If no export exists at all, write the tree yourself: see
[Writing a reader](architecture.md#writing-a-reader).
