# Console Commands

The console's S-expression reader and command interpreter. Forms are registered
in a dict, so adding a new one is a small, local change.

## Interpreter

::: prism.commands.CommandInterpreter

::: prism.commands.parse_fraction

## Values

What a form can hand back besides an element: a function, a segment, a pair,
and a projectivity.

::: prism.commands.Lambda

::: prism.commands.Segment

::: prism.commands.Pair

::: prism.commands.Perspectivity

::: prism.commands.Projectivity

## S-expression reader

::: prism.sexpr
