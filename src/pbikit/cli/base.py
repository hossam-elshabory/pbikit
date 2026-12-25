"""Custom Click command/group classes for pbikit error and JSON handling."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NoReturn, overload, override

import click
from click.exceptions import (
    BadArgumentUsage,
    BadOptionUsage,
    BadParameter,
    MissingParameter,
    NoArgsIsHelpError,
    NoSuchCommand,
    NoSuchOption,
    UsageError,
)

from pbikit.cli.render import (
    envelope_failure,
    format_envelope_json,
    format_human_diagnostic,
    format_human_error,
)
from pbikit.codes import exit_code_for
from pbikit.contract import Diagnostic as ContractDiagnostic
from pbikit.contract import Error
from pbikit.errors import PbikitError, internal_error, user_interrupt_error
from pbikit.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from click.core import Context

__all__ = ["PbikitCommand", "PbikitGroup", "canonical_command_path", "json_requested"]

_JSON_META_KEY = "pbikit.json_requested"
_INTERNAL_FAILURE_MESSAGE = "internal failure"
_USER_INTERRUPT_MESSAGE = "user interrupt"
_logger = get_logger("pbikit.cli")


class _InternalFailureError(Exception):
    """Wrap an unexpected command exception with its canonical command path."""

    def __init__(self, command_path: str | None) -> None:
        super().__init__(_INTERNAL_FAILURE_MESSAGE)
        self.command_path = command_path


class _UserInterruptError(Exception):
    """Wrap a user cancellation with its canonical command path."""

    def __init__(self, command_path: str | None) -> None:
        super().__init__(_USER_INTERRUPT_MESSAGE)
        self.command_path = command_path


@dataclass(frozen=True, slots=True)
class _MainInvocation:
    command: click.Command
    args: Sequence[str] | None
    prog_name: str | None
    complete_var: str | None
    standalone_mode: bool
    windows_expand_args: bool
    extra: dict[str, object]


def json_requested(ctx: Context | None) -> bool:
    """Return whether ``--json`` appeared anywhere in the root argv."""
    if ctx is None:
        return False
    return bool(ctx.find_root().meta.get(_JSON_META_KEY, False))


def canonical_command_path(ctx: Context | None) -> str | None:
    """Return the canonical space-separated subcommand path, excluding the root."""
    if ctx is None:
        return None
    names: list[str] = []
    current: Context | None = ctx
    while current is not None:
        name = current.command.name or current.info_name
        if name is not None and name != "":
            names.append(name)
        current = current.parent
    if len(names) <= 1:
        return None
    names.reverse()
    return " ".join(names[1:])


def _argv_requests_json(args: Sequence[str]) -> bool:
    return any(arg == "--json" or arg.startswith("--json=") for arg in args)


def _make_context(
    command: click.Command,
    info_name: str | None,
    args: list[str],
    parent: Context | None,
    extra: dict[str, object],
) -> Context:
    json_requested_in_args = _argv_requests_json(args)
    try:
        ctx = click.Command.make_context(command, info_name, args, parent=parent, **extra)
    except UsageError as exc:
        if exc.ctx is None:
            exc.ctx = click.Context(command, parent=parent, info_name=info_name)
        raise
    if ctx.parent is None:
        ctx.meta[_JSON_META_KEY] = json_requested_in_args
    return ctx


def _invoke(ctx: Context, call: Callable[[], object]) -> object:
    command_path = canonical_command_path(ctx)
    if command_path is not None:
        _logger.debug("command_invoked", command=command_path)
    try:
        return call()
    except PbikitError as exc:
        if exc.command_path is None:
            exc.command_path = command_path
        raise
    except (_InternalFailureError, _UserInterruptError):
        raise
    except (click.Abort, KeyboardInterrupt) as exc:
        raise _UserInterruptError(command_path) from exc
    except (click.exceptions.ClickException, click.exceptions.Exit):
        raise
    except Exception as exc:
        raise _InternalFailureError(command_path) from exc


def _classify_usage_error(exc: UsageError) -> str:
    if isinstance(exc, NoSuchOption):
        code = "cli.usage.bad-option"
    elif isinstance(exc, NoSuchCommand):
        code = "cli.usage.unknown-command"
    elif isinstance(exc, NoArgsIsHelpError):
        code = "cli.usage.no-command"
    elif isinstance(exc, MissingParameter):
        code = "cli.usage.missing-option"
    elif isinstance(exc, BadOptionUsage):
        code = (
            "cli.usage.missing-option"
            if "requires an argument" in exc.format_message()
            else "cli.usage.bad-option"
        )
    elif isinstance(exc, (BadArgumentUsage, BadParameter)):
        code = "cli.usage.invalid-value"
    else:
        code = "cli.usage.bad-option"
    return code


def _usage_hint(code: str, command: str | None) -> str:
    if code in {"cli.usage.unknown-command", "cli.usage.no-command"}:
        return "Run 'pbikit --help' to see available commands."
    if command is not None:
        return f"Run 'pbikit {command} --help' for valid usage."
    return "Run 'pbikit --help' for valid usage."


def _emit_failure(  # noqa: PLR0913
    error: Error,
    command: str | None,
    *,
    json_mode: bool,
    exit_code: int,
    standalone_mode: bool,
    warnings: tuple[ContractDiagnostic, ...] = (),
) -> object:
    if json_mode:
        envelope = envelope_failure(command, error, warnings=warnings)
        click.echo(format_envelope_json(envelope))
    else:
        click.echo(format_human_error(error), err=True)
        for warning in warnings:
            click.echo(format_human_diagnostic(warning), err=True)
    if standalone_mode:
        sys.exit(exit_code)
    return exit_code


def _log_internal_failure(exc: BaseException | None) -> None:
    exc_info = (type(exc), exc, exc.__traceback__) if exc is not None else False
    _logger.debug(
        "internal_unexpected_error",
        exc_info=exc_info,
        exc_type=type(exc).__name__ if exc is not None else "unknown",
    )


def _main(invocation: _MainInvocation) -> object:
    raw_args = list(sys.argv[1:] if invocation.args is None else invocation.args)
    json_mode = _argv_requests_json(raw_args)
    try:
        try:
            result = click.Command.main(
                invocation.command,
                args=invocation.args,
                prog_name=invocation.prog_name,
                complete_var=invocation.complete_var,
                standalone_mode=False,
                windows_expand_args=invocation.windows_expand_args,
                **invocation.extra,
            )
        except (click.Abort, KeyboardInterrupt) as exc:
            raise _UserInterruptError(None) from exc
    except UsageError as exc:
        code = _classify_usage_error(exc)
        command_path = canonical_command_path(exc.ctx)
        error = Error(
            code=code,
            message=exc.format_message(),
            hint=_usage_hint(code, command_path),
        )
        return _emit_failure(
            error,
            command_path,
            json_mode=json_mode,
            exit_code=2,
            standalone_mode=invocation.standalone_mode,
        )
    except PbikitError as exc:
        error = exc.to_error()
        return _emit_failure(
            error,
            exc.command_path,
            json_mode=json_mode,
            exit_code=exit_code_for(exc.code),
            standalone_mode=invocation.standalone_mode,
            warnings=tuple(exc.warnings),
        )
    except _UserInterruptError as exc:
        return _emit_failure(
            user_interrupt_error(),
            exc.command_path,
            json_mode=json_mode,
            exit_code=exit_code_for("cli.usage.interrupted"),
            standalone_mode=invocation.standalone_mode,
        )
    except _InternalFailureError as exc:
        _log_internal_failure(exc.__cause__)
        return _emit_failure(
            internal_error(),
            exc.command_path,
            json_mode=json_mode,
            exit_code=exit_code_for("internal.unexpected-error"),
            standalone_mode=invocation.standalone_mode,
        )
    except Exception as exc:  # noqa: BLE001
        _log_internal_failure(exc)
        return _emit_failure(
            internal_error(),
            None,
            json_mode=json_mode,
            exit_code=exit_code_for("internal.unexpected-error"),
            standalone_mode=invocation.standalone_mode,
        )
    if not invocation.standalone_mode:
        return result
    if isinstance(result, int) and not isinstance(result, bool):
        sys.exit(result)
    sys.exit(0)


class PbikitCommand(click.Command):
    """Base Click command for pbikit commands."""

    @override
    def make_context(
        self,
        info_name: str | None,
        args: list[str],
        parent: Context | None = None,
        **extra: object,
    ) -> Context:
        return _make_context(self, info_name, args, parent, extra)

    @override
    def invoke(self, ctx: Context) -> object:
        return _invoke(ctx, lambda: click.Command.invoke(self, ctx))

    @overload
    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: Literal[True] = True,  # noqa: FBT002
        windows_expand_args: bool = True,  # noqa: FBT001, FBT002
        **extra: object,
    ) -> NoReturn: ...

    @overload
    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = ...,  # noqa: FBT001
        windows_expand_args: bool = True,  # noqa: FBT001, FBT002
        **extra: object,
    ) -> object: ...

    @override
    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = True,
        windows_expand_args: bool = True,
        **extra: object,
    ) -> object:
        return _main(
            _MainInvocation(
                command=self,
                args=args,
                prog_name=prog_name,
                complete_var=complete_var,
                standalone_mode=standalone_mode,
                windows_expand_args=windows_expand_args,
                extra=extra,
            )
        )


class PbikitGroup(click.Group):
    """Base Click group for pbikit command groups."""

    @override
    def make_context(
        self,
        info_name: str | None,
        args: list[str],
        parent: Context | None = None,
        **extra: object,
    ) -> Context:
        return _make_context(self, info_name, args, parent, extra)

    @override
    def invoke(self, ctx: Context) -> object:
        return _invoke(ctx, lambda: click.Group.invoke(self, ctx))

    @overload
    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: Literal[True] = True,  # noqa: FBT002
        windows_expand_args: bool = True,  # noqa: FBT001, FBT002
        **extra: object,
    ) -> NoReturn: ...

    @overload
    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = ...,  # noqa: FBT001
        windows_expand_args: bool = True,  # noqa: FBT001, FBT002
        **extra: object,
    ) -> object: ...

    @override
    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = True,
        windows_expand_args: bool = True,
        **extra: object,
    ) -> object:
        return _main(
            _MainInvocation(
                command=self,
                args=args,
                prog_name=prog_name,
                complete_var=complete_var,
                standalone_mode=standalone_mode,
                windows_expand_args=windows_expand_args,
                extra=extra,
            )
        )
