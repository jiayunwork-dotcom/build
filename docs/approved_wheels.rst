======================
Approved Wheels
======================

A publisher can restrict which wheels ``build`` installs into the isolated build
environment. Instead of resolving build requirements from a package index, ``build``
then installs them only from a manifest of pre-approved wheel files.

Command line
============

.. code-block:: sh

   $ python -m build --approved-wheels MANIFEST.json SOURCE

``--approved-wheels`` works with every distribution selection. It can be combined with
``--sdist``/``--wheel``, with ``--metadata``, and with ``--verified-release`` (including
``--verified-release --metadata``). When a wheel is built from the sdist, both build
stages use the same manifest snapshot.

It is not allowed together with ``--no-isolation``, ``--skip-dependency-check`` or
``--installer uv``; using any of those exits with status 2.

When the manifest is invalid, a requirement cannot be resolved or an installation
fails, ``build`` exits with status 1 and the build hooks for that distribution are not
run.

The manifest
============

The manifest is a JSON object. Each key is the file name of a wheel in the same
directory as the manifest (without any path separator) and each value is the lowercase
hexadecimal SHA-256 digest of that file:

.. code-block:: json

   {
     "flit_core-3.11.0-py3-none-any.whl": "19b7b9a4c8af44b7c5b2c0b4c5e0bb8b4cc9a8dca5d4d3f2b0a1c9e8d7f6a5b4",
     "setuptools-75.3.0-py3-none-any.whl": "9f2c1f0c2f7a1c3f6c0e9f3b1c5e2a4d8b7f6c5e4d3c2b1a0f9e8d7c6b5a4f3e"
   }

``build`` rejects duplicate keys, file names containing path separators or otherwise not
ending in ``.whl``, entries without a matching file, files that are not regular files
(for example symbolic links or directories), and digest mismatches.

The manifest and the verified wheel bytes are read once, before the build starts.
Later changes to the source directory or to the manifest do not affect that build.

Resolution
==========

The installer only selects packages from the approved wheels. It never consults a
package index, the download cache or externally configured package directories, and it
installs the verified wheel files directly. Direct and transitive requirements may use
package names, version specifiers, extras and environment markers; URL and path
requirements are rejected.

For each distribution, the static build requirements are installed first and the backend
is then asked for additional requirements. Both sets, together with their transitive
dependencies, must be satisfied at the same time. A project installed before the
backend query keeps its original wheel: a requirement that would need a different
version, or another wheel file of the same version, fails the build rather than
replacing it. Conflicting requirements fail; resolution is not retried.

The whole build uses one manifest snapshot, including the metadata query and each stage
of a build via sdist.

Library API
===========

Pass a manifest path to :class:`build.env.DefaultIsolatedEnv`:

.. code-block:: python

   import build.env

   with build.env.DefaultIsolatedEnv(approved_wheels='MANIFEST.json') as env:
       env.install(['flit_core >= 3.11'])
       # ... use env.python_executable ...

The manifest and the referenced files are verified when the ``with`` block is entered;
after that, changes to their directory or to the manifest do not affect installations in
that environment. Installs in the same ``with`` block accumulate: a later ``install``
keeps the requirements that already succeeded. If an install fails, the dependencies and
requirements are restored to their state before the call, so it can be retried, and any
:class:`~build.ProjectBuilder` created from the environment sees the installed packages.

Invalid manifests, unresolvable dependencies and installation errors are reported as
:class:`build.BuildException`.

.. code-block:: python

   import build
   import build.env

   try:
       with build.env.DefaultIsolatedEnv(approved_wheels='MANIFEST.json') as env:
           env.install(['flit_core'])
   except build.BuildException as error:
       print(f'approved wheel installation failed: {error}')
