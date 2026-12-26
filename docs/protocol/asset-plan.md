# Asset plan protocol

An asset plan has one responsibility only: directing an asset library to download
or link assets.

It is generated from the asset requirements of a capsule or an operator library.
For each required asset it identifies the artifact and specifies its source
and acquisition method. A download identifies the source to fetch. A link
identifies the existing resource to use. The plan specifies no storage
destination. The asset library controls storage and links.

The asset library carries out those download or link operations and verifies the
resulting artifacts. The asset plan does not assemble environments, choose a
Python version, execute operators, make a run admission decision, or have its
own lifecycle.
