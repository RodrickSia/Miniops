# Kernel defaults for notebook servers: crisp figures on HiDPI screens. Jupyter records the intended
# display size in the output metadata, so the figures keep their size.
c = get_config()  # noqa: F821 (provided by IPython)
c.InlineBackend.figure_formats = {"retina"}
