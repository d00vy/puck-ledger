# Third-party software and notices

The original application source and associated documentation in this repository are supplied under the MIT License, as stated in `LICENSE`.

The application itself has no bundled third-party JavaScript, fonts, images or Python package dependencies. The Docker image derives from [the official Python image](https://hub.docker.com/_/python), using `python:3.12-slim`. Python, SQLite, the Debian base and their included software are under their own upstream licenses. Those notices are retained in the base image; the Dockerfile does not remove them. See [Python license](https://docs.python.org/3/license.html), [SQLite copyright and public-domain information](https://www.sqlite.org/copyright.html) and [Debian copyright information](https://www.debian.org/legal/licenses/).

The optional manual CI workflow uses external test tools and actions but does not bundle their code into the application:
- [actions/checkout](https://github.com/actions/checkout) (MIT)
- [actions/upload-artifact](https://github.com/actions/upload-artifact) (MIT)
- [Playwright for Python](https://github.com/microsoft/playwright-python) (Apache-2.0) and its installed browser (separate upstream licenses)

There is no license change to third-party components. These links identify provenance; they do not substitute for upstream notices when redistributing the associated components or a built image.
