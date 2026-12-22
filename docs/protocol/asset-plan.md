# Asset plan protocol

An asset plan has one responsibility only: directing an asset library to download
or link assets.

It is generated from the asset requirements of a capsule or an operator library.
For each required asset it states what is to be obtained, where it comes from,
whether the asset library must download or link it, and where it is placed.

The asset library carries out those download or link operations and verifies the
resulting artifacts. The asset plan does not assemble environments, check an
interpreter, execute operators, make a run admission decision, or have its own
lifecycle.
