# -*- encoding: utf-8 -*-

from datetime import datetime
import dateutil.parser
import os, sys, threading, time
import curl_cffi, requests, json
from urllib3.util.retry import Retry
import magic, mimetypes
from zoneinfo import ZoneInfo

# Add return value from thread functionnality, see solutions : https://stackoverflow.com/questions/6893968/how-to-get-the-return-value-from-a-thread
class ThreadWithReturnValue(threading.Thread):
    def __init__(self, group=None, target=None, name=None,
                 args=(), kwargs={}):
        threading.Thread.__init__(self, group, target, name, args, kwargs)
        self._return = None 

    def run(self):
        try:
            if self._target:
                self._return = self._target(*self._args, **self._kwargs)
        finally:
            del self._target, self._args, self._kwargs

class Program():
    def __init__(self, idchannel, handlechannel, auth_token, impersonateBrowser, additionalRequests, tz, dateFormats):
        self.idchannel = idchannel
        self.handlechannel = handlechannel
        self.auth_token = auth_token
        self.impersonateBrowser = impersonateBrowser
        self.additionalRequests = additionalRequests       
        self.tzinfo = ZoneInfo(tz)
        self.dateFormats = dateFormats
        self.sessionOdysee = None

        self.initSessionOdysee()
        self.initLoggingFile()
        self.initResultFile()
            
    def initLoggingFile(self):
        loggingfilename = "videosstats_" + self.idchannel
        self.loggingfile = open(loggingfilename + ".log", "a", encoding="utf-8")
    
    def initResultFile(self):
        dateNow = self.getDateNow()
        resultfilename = "videosstats_" + self.idchannel + "_" + dateNow['dateFileString'] +  ".txt"
        self.resultfile = open(resultfilename, "w", encoding="utf-8")
    
    def getDateNow(self):
        timestamp_now = datetime.now().timestamp()
        date = datetime.fromtimestamp(timestamp_now, self.tzinfo)
        dateString = date.strftime(self.dateFormats['dateString'])
        dateDBString = date.strftime(self.dateFormats['dateDBString'])
        dateFileString = date.strftime(self.dateFormats['dateFileString'])
        
        dateNow = {"dateString": dateString, "dateDBString": dateDBString, "dateFileString": dateFileString}
        
        return dateNow

    def writelog(self, message):
        dateNow = self.getDateNow()
        self.loggingfile.write(dateNow["dateString"] + " : " + message + "\n")
        # Write in real time
        self.loggingfile.flush()
            
    def writeresult(self, message):
        self.resultfile.write(message)
        # Write in real time
        #self.resultfile.flush()

    def initSessionOdysee(self):
        self.sessionOdysee = self.create_session()

    def create_session(
        self,
        retries=3,
        backoff_factor=1,
        backoff_jitter=0.5,
        allowed_methods=frozenset(["GET", "POST", "HEAD", "OPTIONS"]),
        status_forcelist=(408, 425, 429, 500, 502, 503, 504),
    ):
        """Return a requests Session with sensible retry and backoff defaults."""
        session = requests.Session()

        retry = Retry(
            total=retries,
            backoff_factor=backoff_factor,
            backoff_jitter=backoff_jitter,
            allowed_methods=allowed_methods,
            status_forcelist=status_forcelist,
            raise_on_status=False
        )

        adapter = requests.adapters.HTTPAdapter(max_retries=retry)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session

    def initChannel(self):
        # Get handle from idchannel
        channelInfosURL = 'https://api.na-backend.odysee.com/api/v1/proxy?m=claim_search'
        headers = {"Content-Type": "application/json-rpc", "Origin": "https://odysee.com", "Referer": "https://odysee.com"}
        data = {
            "jsonrpc": "2.0",
            "method": "claim_search",
            "params": {
                "page_size": 999, # automatically set to 50 in response
                "page": 1,
                "no_totals": False,
                "claim_ids": [self.idchannel]
            }
        }
        print(channelInfosURL)
        try:
            response = curl_cffi.post(channelInfosURL, json=data, headers=headers, timeout=(3.05, 20), impersonate=self.impersonateBrowser)
            if response.status_code == 200:
                channelInfosResponse = response.text
                channel_json = json.loads(channelInfosResponse)       

                result = channel_json.get('result')
                items = result.get('items')
                if len(items) == 0:
                    print(f"[×] channel={self.idchannel} Impossible to find idchannel on Odysee API")
                    self.writelog(f"[×] channel={self.idchannel} Impossible to find idchannel on Odysee API")
                    self.exitProgram()
                else:
                    item = items[0]
                    canonical_url = item.get('canonical_url')
                    self.handlechannel = canonical_url.replace('lbry://@', '').replace('#', ':')
            else:
                print(f"[×] channel={self.idchannel} Response of channelInfosURL {channelInfosURL} isn't OK : {response.status_code} {response.text}")
                self.writelog(f"[×] channel={self.idchannel} Response of channelInfosURL {channelInfosURL} isn't OK : {response.status_code} {response.text}")
                self.exitProgram()
        except Exception as e:
            print(f"[×] channel={self.idchannel} Error channelInfosURL {channelInfosURL} : {e}")
            self.writelog(f"[×] channel={self.idchannel} Error channelInfosURL {channelInfosURL} : {e}")
            self.exitProgram()
            
        self.urlchannel = 'https://www.odysee.com/@' + self.handlechannel

    # Used when errors/exceptions occured and when we want to exit right now
    def exitProgram(self):
        self.writelog("Execution had errors")
        self.writelog("Ending program")
        self.clean()
        #sys.exit(1)
        os._exit(1)
    
    # Used at the end of program without errors/exceptions and when errors/exception occured
    def clean(self):
        try:
            # Close Files
            self.loggingfile.close()
            self.resultfile.close()
        except Exception as e:
            print("Error cleaning up : " + str(e))

    def getViewCount(self, auth_token, claim_id):
        viewCount = None
        
        viewcountURL = 'https://api.odysee.com/file/view_count'
        headers = {"Origin": "https://odysee.com", "Referer": "https://odysee.com"}
        data = {"auth_token": auth_token, "claim_id": claim_id}

        # This request can sometimes fails and returns HTTP 200 outputing "status code: 429" or timeout message or other Odysee internal messages.
        # So we try again with a backoff_factor
        timeout = 10
        backoff_factor = 1
        max_retries = 5
        for attempt in range(1, max_retries + 1):
            errorViewCount = False
            try:
                response = curl_cffi.post(viewcountURL, data=data, headers=headers, timeout=(3.05, 20), impersonate=self.impersonateBrowser)
                if response.status_code == 200:
                    viewcountResponse = response.text
                    viewcount_json = json.loads(viewcountResponse)

                    if viewcount_json["success"]:
                        viewCount = viewcount_json["data"][0]
                        errorViewCount = False
                        break
                    else:
                        print(f"[×] claim_id={claim_id} Error getting view_count viewcountURL={viewcountURL} data={data} : {viewcount_json['error']}")
                        self.writelog(f"[×] claim_id={claim_id} Error getting view_count viewcountURL={viewcountURL} data={data} : {viewcount_json['error']}")
                        errorViewCount = True
                else:
                    print(f"[×] claim_id={claim_id} Response of viewcountURL {viewcountURL} isn't OK : {response.status_code} {response.text}")
                    self.writelog(f"[×] claim_id={claim_id} Response of viewcountURL {viewcountURL} isn't OK : {response.status_code} {response.text}")
                    errorViewCount = True                    
            except Exception as e:
                print(f"[×] claim_id={claim_id} Error viewcountURL {viewcountURL} : {e}")
                self.writelog(f"[×] claim_id={claim_id} Error viewcountURL {viewcountURL} : {e}")
                errorViewCount = True

            if errorViewCount is True and attempt < max_retries:
                time.sleep(backoff_factor * (2 ** (attempt - 1)) * timeout)
                
        if errorViewCount is True:
            print(f"[×] claim_id={claim_id} Error after {max_retries} retries viewcountURL {viewcountURL}")
            self.writelog(f"[×] claim_id={claim_id} Error after {max_retries} retries viewcountURL {viewcountURL}")
            self.exitProgram()                
            
        return viewCount

    def getReactions(self, auth_token, claim_id):
        reactions = {"likeCount": None, "dislikeCount": None}
        
        reactionsURL = 'https://api.odysee.com/reaction/list'
        headers = {"Origin": "https://odysee.com", "Referer": "https://odysee.com"}
        data = {"auth_token": auth_token, "claim_ids": claim_id}

        # This request can sometimes fails and returns HTTP 200 outputing "status code: 429" or timeout message or other Odysee internal messages.
        # So we try again with a backoff_factor
        timeout = 10
        backoff_factor = 1
        max_retries = 5
        for attempt in range(1, max_retries + 1):
            errorReactionList = False        
            try:
                response = curl_cffi.post(reactionsURL, data=data, headers=headers, timeout=(3.05, 20), impersonate=self.impersonateBrowser)
                if response.status_code == 200:
                    reactionsResponse = response.text
                    reactions_json = json.loads(reactionsResponse)

                    if reactions_json["success"]:
                        reactions['likeCount'] = reactions_json["data"]["others_reactions"][claim_id]["like"]
                        reactions['dislikeCount'] = reactions_json["data"]["others_reactions"][claim_id]["dislike"]
                        errorReactionList = False
                        break
                    else:
                        print(f"[×] claim_id={claim_id} Error getting reaction/list reactionsURL={reactionsURL} data={data} : {reactions_json['error']}")
                        self.writelog(f"[×] claim_id={claim_id} Error getting view_count reactionsURL={reactionsURL} data={data} : {reactions_json['error']}")
                        errorReactionList = True
                else:
                    print(f"[×] claim_id={claim_id} Response of reactionsURL {reactionsURL} isn't OK : {response.status_code} {response.text}")
                    self.writelog(f"[×] claim_id={claim_id} Response of reactionsURL {reactionsURL} isn't OK : {response.status_code} {response.text}")
                    errorReactionList = True
            except Exception as e:
                print(f"[×] claim_id={claim_id} Error reactionsURL {reactionsURL} : {e}")
                self.writelog(f"[×] claim_id={claim_id} Error reactionsURL {reactionsURL} : {e}")
                errorReactionList = True

            if errorReactionList is True and attempt < max_retries:
                time.sleep(backoff_factor * (2 ** (attempt - 1)) * timeout)
                
        if errorReactionList is True:
            print(f"[×] claim_id={claim_id} Error after {max_retries} retries reactionsURL {reactionsURL}")
            self.writelog(f"[×] claim_id={claim_id} Error after {max_retries} retries reactionsURL {reactionsURL}")
            self.exitProgram()

        return reactions

    def getCommentsCount(self, auth_token, claim_id):
        commentCount = None
        
        commentsURL = 'https://comments.odysee.tv/api/v2?m=comment.List'
        headers = {"Content-Type": "application/json", "Origin": "https://odysee.com", "Referer": "https://odysee.com"}
        data = {
              "jsonrpc": "2.0",
              "auth_token": auth_token,
              "id": 1,
              "method": "comment.List",
              "params": {
                "page": 1,
                "claim_id": claim_id,
                "page_size": 1,
                "top_level": False,
                "sort_by": 0
              }
        }
        
        # This request can sometimes fails and returns HTTP 200 outputing "status code: 429" or timeout message or other Odysee internal messages.
        # So we try again with a backoff_factor
        timeout = 10
        backoff_factor = 1
        max_retries = 5
        for attempt in range(1, max_retries + 1):
            errorCommentList = False
            try:
                response = curl_cffi.post(commentsURL, json=data, headers=headers, timeout=(3.05, 20), impersonate=self.impersonateBrowser)
                if response.status_code == 200:
                    commentsResponse = response.text
                    comments_json = json.loads(commentsResponse)
                
                    if 'error' not in comments_json:
                        result = comments_json.get('result')
                        commentCount = result.get("total_items")
                        errorCommentList = False
                        break
                    else:
                        print(f"[×] claim_id={claim_id} Error getting comment.List commentsURL={commentsURL} data={data} : {comments_json['error']['message']}")
                        self.writelog(f"[×] claim_id={claim_id} Error getting comment.List commentsURL={commentsURL} data={data} : {comments_json['error']['message']}")
                        errorCommentList = True
                else:
                    print(f"[×] claim_id={claim_id} Response of commentsURL {commentsURL} isn't OK : {response.status_code} {response.text}")
                    self.writelog(f"[×] claim_id={claim_id} Response of commentsURL {commentsURL} isn't OK : {response.status_code} {response.text}")
                    errorCommentList = True
            except Exception as e:
                print(f"[×] claim_id={claim_id} Error commentsURL {commentsURL} : {e}")
                self.writelog(f"[×] claim_id={claim_id} Error commentsURL {commentsURL} : {e}")
                errorCommentList = True

            if errorCommentList is True and attempt < max_retries:
                time.sleep(backoff_factor * (2 ** (attempt - 1)) * timeout)

        if errorCommentList is True:
            print(f"[×] claim_id={claim_id} Error after {max_retries} retries commentsURL {commentsURL}")
            self.writelog(f"[×] claim_id={claim_id} Error after {max_retries} retries commentsURL {commentsURL}")
            self.exitProgram()

        return commentCount
    
    def main(self):
        print("Starting program")
        self.writelog("Starting program")
        self.initChannel()

        self.writeresult("Channel " + self.urlchannel + " id : " + self.idchannel)
        self.writeresult("\n\n")
        
        # Get new auth_token if not connected
        if not self.auth_token:
            auth_tokenURL = 'https://api.odysee.com/user/new'
            headers = {"Content-Type": "application/json-rpc", "Origin": "https://odysee.com", "Referer": "https://odysee.com"}
            try:
                response = curl_cffi.post(auth_tokenURL, headers=headers, timeout=(3.05, 20), impersonate=self.impersonateBrowser)
                if response.status_code == 200:
                    auth_tokenResponse = response.text
                    auth_token_json = json.loads(auth_tokenResponse)
                    if auth_token_json["success"]:
                        self.auth_token = auth_token_json["data"]["auth_token"]
                    else:
                        print(f"[×] Error getting auth_token auth_tokenURL={auth_tokenURL} data={data} : {auth_token_json['error']}")
                        self.writelog(f"[×] Error getting auth_token auth_tokenURL={auth_tokenURL} data={data} : {auth_token_json['error']}")
                        self.exitProgram()
                else:
                    print(f"[×] claim_id={claim_id} Response of auth_tokenURL {auth_tokenURL} isn't OK : {response.status_code} {response.text}")
                    self.writelog(f"[×] claim_id={claim_id} Response of auth_tokenURL {auth_tokenURL} isn't OK : {response.status_code} {response.text}")
                    self.exitProgram()                
            except Exception as e:           
                print(f"[×] Error auth_tokenURL {auth_tokenURL} : {e}")
                self.writelog(f"[×] Error auth_tokenURL {auth_tokenURL} : {e}")
                self.exitProgram()
            
        # Get content of Odysee channel
        claimsURL = 'https://api.na-backend.odysee.com/api/v1/proxy?m=claim_search'
        headers = {"Content-Type": "application/json-rpc", "Origin": "https://odysee.com", "Referer": "https://odysee.com"}
        dataClaimsURL = {
            "jsonrpc": "2.0",
            "auth_token": self.auth_token,
            "method": "claim_search",
            "params": {
                "page_size": 999, # automatically set to 50 in response
                "page": 1,
                "no_totals": False,
                "order_by": [
                    "release_time"
                ],
                "channel_ids": [
                    self.idchannel
                ]
            }
        }
        print(claimsURL)
        
        page = 1
        hasMorePagesClaims = True
        claimsChannel = []

        # This request can sometimes fails and returns HTTP 200 outputing "status code: 429" or timeout message or other Odysee internal messages.
        # So we try again with a backoff_factor
        timeout = 10
        backoff_factor = 1
        max_retries = 5
        while hasMorePagesClaims is True:
            for attempt in range(1, max_retries + 1):
                errorClaimSearch = False          
                dataClaimsURL['params']['page'] = page
                print(claimsURL)
                print(dataClaimsURL)
                try:
                    response = curl_cffi.post(claimsURL, json=dataClaimsURL, headers=headers, timeout=(3.05, 20), impersonate=self.impersonateBrowser)
                    if response.status_code == 200:
                        claimsResponse = response.text
                        claims_json = json.loads(claimsResponse)
                        if 'error' in claims_json:
                            print(f"[×] Error getting claims claimsURL={claimsURL} data={dataClaimsURL} : {claims_json['error']['message']}")
                            self.writelog(f"[×] Error getting claims claimsURL={claimsURL} data={dataClaimsURL} : {claims_json['error']['message']}")
                            errorClaimSearch = True
                        else:
                            errorClaimSearch = False
                            break
                    else:                   
                        print(f"[×] Response of claimsURL {claimsURL} isn't OK : {response.status_code} {response.text}")
                        self.writelog(f"[×] Response of claimsURL {claimsURL} isn't OK : {response.status_code} {response.text}")
                        errorClaimSearch = True
                except Exception as e:
                    print(f"[×] Error claimsURL {claimsURL} : {e}")
                    self.writelog(f"[×] Error claimsURL {claimsURL} : {e}")
                    errorClaimSearch = True

                if errorClaimSearch is True and attempt < max_retries:
                    time.sleep(backoff_factor * (2 ** (attempt - 1)) * timeout)
                    
            if errorClaimSearch is True:
                print(f"[×] Error after {max_retries} retries claimsURL {claimsURL}")
                self.writelog(f"[×] Error after {max_retries} retries claimsURL {claimsURL}")
                self.exitProgram()                

            result = claims_json.get('result')
            items = result.get('items')
            total_pages = result.get('total_pages')

            for item in items:
                claimsChannel.append(item)

            page = page + 1
            if page > total_pages:
                hasMorePagesClaims = False

            time.sleep(5)

        print(f"{len(claimsChannel)} items in channel")
        
        # Process each claim of channel
        for item in claimsChannel:
            url = item.get('canonical_url').replace('lbry://@', 'https://odysee.com/@').replace('#', ':')
            claim_id = item.get('claim_id')
            print(url)
            self.writeresult(url)
            self.writeresult("\n")

            if "release_time" in item.get('value'):
                dateContent = item.get('value').get('release_time')
            else:
                dateContent = item.get("timestamp")

            dateContent_text = datetime.fromtimestamp(int(dateContent), self.tzinfo).strftime(self.dateFormats['dateString'])

            claim_type = item.get('value_type')
            reposted_claim = item.get('reposted_claim')

            value = None
            claim_id_additionnalreq = None
            if claim_type == 'repost':
                # reposted_claim can be missing here
                if reposted_claim is not None:
                    value = reposted_claim.get('value')
                    claim_id_additionnalreq = reposted_claim.get('claim_id')
            else:
                value = item.get('value')
                claim_id_additionnalreq = claim_id

            title = None
            description = None
            duration = None
            durationString = None
            stream_type = None
            if value is not None:
                title = value.get('title')
                description = value.get('description')
                stream_type = value.get('stream_type')
                

                # For video and audio, we get duration of file
                if stream_type in ('video', 'audio'):
                    duration = value.get(stream_type).get('duration')
                
                    hours = duration // 3600
                    minutes = (duration % 3600) // 60
                    seconds = (duration % 3600) % 60
                    if hours > 0:
                        durationString = '{:02d}H{:02d}M{:02d}S'.format(hours, minutes, seconds)
                    elif minutes > 0:
                        durationString = '{:02d}M{:02d}S'.format(minutes, seconds)
                    else:
                        durationString = '{:02d}S'.format(seconds)
            
            # If auth_token couldn't be retrieved, we don't get viewCount and like/dislikeCount
            viewCount = None
            reactions = {"likeCount": None, "dislikeCount": None}
            commentCount = None
            threads = []
            if self.auth_token is not None and claim_id_additionnalreq is not None:
                # View count
                if self.additionalRequests['getViewCount'] is True:
                    time.sleep(0.5)
                    threadGetViewCount = ThreadWithReturnValue(target=self.getViewCount, kwargs={"auth_token": self.auth_token, "claim_id": claim_id_additionnalreq})
                    threadGetViewCount.start()
                    threads.append(threadGetViewCount)

                # Like/dislike count
                if self.additionalRequests['getReactions'] is True:
                    time.sleep(0.5)
                    threadGetReactions = ThreadWithReturnValue(target=self.getReactions, kwargs={"auth_token": self.auth_token, "claim_id": claim_id_additionnalreq})
                    threadGetReactions.start()
                    threads.append(threadGetReactions)
                                                       
            # Comment count
            if self.additionalRequests['getCommentsCount'] is True:
                time.sleep(0.5)
                if claim_id_additionnalreq is not None:
                    threadGetCommentsCount = ThreadWithReturnValue(target=self.getCommentsCount, kwargs={"auth_token": self.auth_token, "claim_id": claim_id_additionnalreq})
                    threadGetCommentsCount.start()
                    threads.append(threadGetCommentsCount)               

            # Wait for threads to finish and store their returned value
            for thread in threads:
                thread.join()

            if self.auth_token is not None and claim_id_additionnalreq is not None:
                if self.additionalRequests['getViewCount'] is True:
                    viewCount = threadGetViewCount._return
                if self.additionalRequests['getReactions'] is True:
                    reactions = threadGetReactions._return
            if claim_id_additionnalreq is not None:    
                if self.additionalRequests['getCommentsCount'] is True:
                    commentCount = threadGetCommentsCount._return                    

            print("Date : " + dateContent_text)
            self.writeresult("Date : " + dateContent_text)

            if self.additionalRequests['getThumbnail'] is True and value is not None:
                time.sleep(1)
                # Thumbnail can be empty (playlist)
                if value.get('thumbnail') is not None:
                    thumbnail_url = value.get('thumbnail').get('url')
                    try:
                        response = curl_cffi.get(thumbnail_url, stream = True, timeout=(3.05, 20), impersonate=self.impersonateBrowser)
                        if response.status_code == 200:
                            thumbnailInfosResponse = response.content

                            # Download file without extension
                            filethumbnail = claim_id + "_thumbnail_" + datetime.fromtimestamp(datetime.now().timestamp(), self.tzinfo).strftime(self.dateFormats['dateFileString'])
                            fthumbnail = open(filethumbnail, "wb")
                            fthumbnail.write(thumbnailInfosResponse)
                            fthumbnail.close()

                            # Guess mimetype, guess file extension then rename file with extension
                            fileMimetype = magic.from_file(filethumbnail, mime=True)
                            fileExtension = mimetypes.guess_extension(fileMimetype)
                            if fileExtension is not None:
                                newfilethumbnail = filethumbnail + fileExtension
                                os.rename(filethumbnail, newfilethumbnail)
                            else:
                                print(f"[×] claim_id={claim_id_additionnalreq} filethumbnail={filethumbnail} Couldn't guess file extension mimetype={fileMimetype}, we keep file without extension")
                                self.writelog(f"[×] claim_id={claim_id_additionnalreq} filethumbnail={filethumbnail} Couldn't guess file extension mimetype={fileMimetype}, we keep file without extension")
                        else:
                            print(f"[×] claim_id={claim_id_additionnalreq} Response of thumbnail_url {thumbnail_url} isn't OK : {response.status_code} {response.text}")
                            self.writelog(f"[×] claim_id={claim_id_additionnalreq} Response of thumbnail_url {thumbnail_url} isn't OK : {response.status_code} {response.text}")
                            self.exitProgram()
                    except Exception as e:
                        print(f"[×] Erreur thumbnail : {e}")
                        print(f"[×] claim_id={claim_id_additionnalreq} Error thumbnail_url {thumbnail_url} : {e}")
                        self.writelog(f"[×] claim_id={claim_id_additionnalreq} Error thumbnail_url {thumbnail_url} : {e}")
                        self.exitProgram()                        

            self.writeresult("\n")
            print("Id : " + str(claim_id))
            self.writeresult("Id : " + str(claim_id))
            self.writeresult("\n")
            print("Title : " + str(title))
            self.writeresult("Title : " + str(title))
            self.writeresult("\n")
            if stream_type in ('video', 'audio'):                
                print("Duration : " + str(durationString))
                self.writeresult("Duration : " + str(durationString))
                self.writeresult("\n")
            print("Description : " + str(description))
            self.writeresult("Description : " + str(description))
            self.writeresult("\n")
            if self.additionalRequests['getViewCount'] is True:
                print("Views : " + str(viewCount))
                self.writeresult("Views : " + str(viewCount))
                self.writeresult("\n")
            if self.additionalRequests['getReactions'] is True:
                print("Likes : " + str(reactions['likeCount']))
                self.writeresult("Likes : " + str(reactions['likeCount']))
                self.writeresult("\n")
                print("Dislikes : " + str(reactions['dislikeCount']))
                self.writeresult("Dislikes : " + str(reactions['dislikeCount']))
                self.writeresult("\n")
            if self.additionalRequests['getCommentsCount'] is True:
                print("Comments : " + str(commentCount))
                self.writeresult("Comments : " + str(commentCount))
                self.writeresult("\n")

            if claim_type == 'repost' and reposted_claim is not None:                   
                self.writeresult("\nOriginal content :\n")
                self.writeresult("URL : " + reposted_claim.get('canonical_url').replace('lbry://@', 'https://odysee.com/@').replace('#', ':'))
                self.writeresult("\n")
                self.writeresult("Id : " + reposted_claim.get('claim_id'))
                self.writeresult("\n")

                if "release_time" in reposted_claim.get('value'):
                    dateContent = reposted_claim.get('value').get('release_time')
                else:
                    dateContent = reposted_claim.get("timestamp")
                
                self.writeresult("Date original content : " + datetime.fromtimestamp(int(dateContent), self.tzinfo).strftime(self.dateFormats['dateString']))
                self.writeresult("\n")

                if reposted_claim.get('signing_channel').get('canonical_url') is not None:
                    canonical_url = reposted_claim.get('signing_channel').get('canonical_url').replace('lbry://@', 'https://odysee.com/@').replace('#', ':')
                    channel_id = reposted_claim.get('signing_channel').get('claim_id')
                else:
                    canonical_url = "Anonymous"
                    channel_id = reposted_claim.get('signing_channel').get('channel_id')
                
                self.writeresult("Author : " + canonical_url + " (" + channel_id + ")")
                self.writeresult("\n")

            self.writeresult("\n")
            time.sleep(2)        

        print("Execution was OK")
        self.writelog("Execution was OK")
        print("Ending program")
        self.writelog("Ending program")
        self.clean()

if __name__ == "__main__":
    # Odysee
    handlechannel = '' # What's come after https://odysee.com/@
    idchannel = '' # idchannel is "Claim ID" value on About page of channel
    auth_token = "" # facultative. Get it from your cookies when connected to your Odysee account
    impersonateBrowser = "firefox"
    additionalRequests = {'getThumbnail': False, 'getViewCount': True, 'getReactions': True, 'getCommentsCount': True}

    # Format
    tz = "Europe/Paris"
    dateFormats = {"dateString": "%d/%m/%Y %H:%M:%S", "dateDBString": "%Y-%m-%d %H:%M:%S", "dateFileString": "%d%m%Y%H%M%S"}
    
    # Launch
    program = Program(idchannel, handlechannel, auth_token, impersonateBrowser, additionalRequests, tz, dateFormats)
    program.main()

