# odysee
Export Odysee videos informations and comments

videos.py : export videos informations of an Odysee channel<br />
comment.py : export comments of videos of an Odysee channel<br />

Modules used and some edits to do :<br />
- I use autoindent (https://github.com/ANoneTypeOn/autoindent) and made some small edits.<br />
See my version : https://github.com/night-0909/autoindent<br />

Odysee is now rate-limiting requests even with curl_cffi, sleeps and auth_token from an Odysee account.<br />
So using retry strategies is needed.<br />
Right now, it seems to work.
