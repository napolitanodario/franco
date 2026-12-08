"""Saving / overwriting graph files. Shared by the 'Graph' and 'Edit costs' tabs."""
from __future__ import annotations

import logging
from pathlib import Path
from tkinter import filedialog, messagebox

from app import config

log = logging.getLogger("app")


def split_graph_path(path) -> tuple[str, Path]:
    """File path -> (format, base path without extension) as expected by GraphBuilder.save()."""
    p = Path(path)
    suffix = p.suffix.lower().lstrip(".")
    if suffix == "parquet":
        for tail in ("_nodes.parquet", "_edges.parquet"):
            if p.name.endswith(tail):
                return "parquet", p.with_name(p.name[: -len(tail)])
        return "parquet", p.with_suffix("")
    if suffix == "osm":
        suffix = "xml"
    if suffix not in config.SAVE_FORMATS:
        raise ValueError(f"unsupported graph file: {p.name}")
    return suffix, p.with_suffix("")


def target_names(fmt: str, base: Path) -> list[str]:
    if fmt == "parquet":
        return [f"{base.name}_nodes.parquet", f"{base.name}_edges.parquet"]
    return [f"{base.name}.{fmt}"]


def save_graph(ctx, fmt: str, base, on_saved=None) -> None:
    """Save ctx.graph in a worker thread; on success the graph is marked as saved."""
    graph = ctx.graph
    if graph is None:
        return ctx.warn("Nothing to save: build or load a graph first")
    if fmt == "xml" and ctx.graph_dirty and not messagebox.askyesno(
            "OSM XML", "OSM XML cannot store edited costs: the changes would be lost in the file.\n\n"
                       "Save anyway?"):
        return

    def done(paths):
        ctx.graph_files = [Path(p) for p in paths]
        ctx.graph_dirty = False
        log.info("Saved: %s", ", ".join(Path(p).name for p in paths))
        ctx.set_status("Saved: " + ", ".join(Path(p).name for p in paths))
        ctx.events.publish("graph_saved", ctx.graph_files)
        if on_saved:
            on_saved(paths)

    log.info("Saving graph as %s: %s", fmt, ", ".join(target_names(fmt, Path(base))))
    ctx.run_async(lambda: ctx.get_builder().save(graph, fmt, base), done, busy="Saving graph...")


def save_as(ctx, on_saved=None) -> None:
    """Ask for a file name, then save. The format comes from the extension."""
    config.DATA_DIR.mkdir(exist_ok=True)
    chosen = filedialog.asksaveasfilename(
        title="Save graph as", initialdir=config.DATA_DIR, initialfile="area",
        defaultextension="." + config.DEFAULT_SAVE_FORMAT,
        filetypes=[("GraphML", "*.graphml"), ("GeoPackage", "*.gpkg"), ("Parquet", "*.parquet")])
    if chosen:
        fmt, base = split_graph_path(chosen)
        save_graph(ctx, fmt, base, on_saved)


def overwrite_source(ctx, on_saved=None) -> None:
    """Write the graph back to the file(s) it was loaded from / last saved to."""
    if ctx.graph is None:
        return ctx.warn("No graph loaded")
    if not ctx.graph_files:
        if messagebox.askyesno("No file yet", "This graph has not been saved yet.\n\nSave it as a new file?"):
            save_as(ctx, on_saved)
        return
    fmt, base = split_graph_path(ctx.graph_files[0])
    if fmt == "xml":
        return messagebox.showwarning(
            "OSM XML", "OSM XML cannot store edited costs, so this file cannot be overwritten.\n\n"
                       "Use 'Save as...' with GraphML, GeoPackage or Parquet.")
    names = "\n".join(target_names(fmt, base))
    if messagebox.askyesno("Overwrite file", f"Overwrite the previous file with the current graph?\n\n{names}"):
        save_graph(ctx, fmt, base, on_saved)
