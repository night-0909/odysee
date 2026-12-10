# -*- encoding: utf-8 -*-

from datetime import datetime
import dateutil.parser
import sys, time
import curl_cffi, requests, json
from urllib3.util.retry import Retry
from autoindent import Indent
from zoneinfo import ZoneInfo

class Program():
    def __init__(self, idchannel, handlechannel, auth_token, impersonateBrowser, tz, dateFormats):
        self.idchannel = idchannel
        self.handlechannel = handlechannel
        self.auth_token = auth_token
        self.impersonateBrowser = impersonateBrowser
        self.tzinfo = ZoneInfo(tz)
        self.dateFormats = dateFormats
        self.indentReply = 4
        self.sessionOdysee = None

        self.initSessionOdysee()        
        self.initLoggingFile()
        self.initResultFile()
            
    def initLoggingFile(self):
        loggingfilename = "comments_" + self.idchannel
        self.loggingfile = open(loggingfilename + ".log", "a", encoding="utf-8")
    
    def initResultFile(self):
        dateNow = self.getDateNow()
        resultfilename = "comments_" + self.idchannel + "_" + dateNow['dateFileString'] +  ".txt"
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
        sys.exit(1)
    
    # Used at the end of program without errors/exceptions and when errors/exception occured
    def clean(self):
        try:
            # Close Files
            self.loggingfile.close()
            self.resultfile.close()
        except Exception as e:
            print("Error cleaning up : " + str(e))
            
    def getComments(self, auth_token, claim_id, page):
        comments = None
        
        commentsURL = 'https://comments.odysee.tv/api/v2?m=comment.List'
        headers = {"Content-Type": "application/json", "Origin": "https://odysee.com", "Referer": "https://odysee.com"}
        data = {
              "jsonrpc": "2.0",
              "id": 1,
              "auth_token": auth_token,
              "method": "comment.List",
              "params": {
                "page": page,
                "claim_id": claim_id,
                "page_size": 999, # automatically set to 600 in response
                "top_level": False,
                "sort_by": 0
              }
        }
        print(commentsURL)
        print(data)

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
                    result = comments_json.get('result')
                    if 'error' in comments_json:
                        print(f"[×] claim_id={claim_id} Error getting comment.List commentsURL={commentsURL} data={data} : {comments_json['error']['message']}")
                        self.writelog(f"[×] claim_id={claim_id} Error getting comment.List commentsURL={commentsURL} data={data} : {comments_json['error']['message']}")
                        errorCommentList = True
                    else:
                        # Sometimes 'items' key is missing in result
                        comments = result
                        errorCommentList = False
                        break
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

        return comments  

    # Add a new key for each comment on the list for sub replies
    def augment_replies(self, base_comments):
        augmented_comments = []
        
        for base in base_comments:
            base["sub_replies"] = []
            augmented_comments.append(base)
            
        return augmented_comments

    # Find the replies belonging to base_comments
    def find_replies(self, all_replies, base_comments):
        lvl_comment = []
        
        for rep in all_replies:
            for base in base_comments:
                if rep["parent_id"] == base["comment_id"]:
                    # Each reply may have more sub-replies.
                    # We allocate the space for them.
                    rep["sub_replies"] = []
                    lvl_comment.append(rep)

        return lvl_comment

    # Arrange raw comments list to a list of comments with their replies
    def arrange_comments(self, auth_token, comments):
        root_comments = []
        all_replies = []
        channel_ids = []
        channel_infos = {}
        
        for comment in comments:
            if "parent_id" in comment:
                all_replies.append(comment)
            else:
                root_comments.append(comment)

            if comment['channel_id'] not in channel_ids:
                channel_ids.append(comment['channel_id'])
        
        # Search channel_title for each channel that comments
        # Can be optimized if I make only one call to claim_search at the end of all comments
        if len(comments) > 0:
            pageChannels = 1
            hasMorePagesChannels = True
            # This request can sometimes fails and returns HTTP 200 outputing "status code: 429" or timeout message or other Odysee internal messages.
            # So we try again with a backoff_factor
            timeout = 10
            backoff_factor = 1
            max_retries = 5
            while hasMorePagesChannels is True :
                channelInfosURL = 'https://api.na-backend.odysee.com/api/v1/proxy?m=claim_search'
                headers = {"Content-Type": "application/json-rpc", "Origin": "https://odysee.com", "Referer": "https://odysee.com"}
                data = {
                    "jsonrpc": "2.0",
                    "method": "claim_search",
                    "auth_token": auth_token,
                    "params": {
                        "page_size": 999, # automatically set to 50 in response
                        "page": pageChannels,
                        "no_totals": False,
                        "claim_ids": channel_ids
                    }
                }
                print(channelInfosURL)
                
                for attempt in range(1, max_retries + 1):
                    errorClaimSearch = False
                    try:
                        response = curl_cffi.post(channelInfosURL, json=data, headers=headers, timeout=(3.05, 20), impersonate=self.impersonateBrowser)
                        if response.status_code == 200:
                            channelInfosResponse = response.text
                            channel_json = json.loads(channelInfosResponse)
                            if 'error' in channel_json:
                                print(f"[×] channel_ids={channel_ids} Error getting claim_search channelInfosURL={channelInfosURL} data={data} : {channel_json['error']['message']}")
                                self.writelog(f"[×] channel_ids={channel_ids} Error getting claim_search channelInfosURL={channelInfosURL} data={data} : {channel_json['error']['message']}")
                                errorClaimSearch = True
                            else:
                                errorClaimSearch = False
                                break
                        else:
                            print(f"[×] channel_ids={channel_ids} Response of channelInfosURL {channelInfosURL} isn't OK : {response.status_code} {response.text}")
                            self.writelog(f"[×] channel_ids={channel_ids} Response of channelInfosURL {channelInfosURL} isn't OK : {response.status_code} {response.text}")
                            errorClaimSearch = True
                    except Exception as e:
                        print(f"[×] channel_ids={channel_ids} Error channelInfosURL {channelInfosURL} : {e}")
                        self.writelog(f"[×] channel_ids={channel_ids} Error channelInfosURL {channelInfosURL} : {e}")
                        errorClaimSearch = True

                    if errorClaimSearch is True and attempt < max_retries:
                        time.sleep(backoff_factor * (2 ** (attempt - 1)) * timeout)
                        
                if errorClaimSearch is True:
                    print(f"[×] channel_ids={channel_ids} Error channelInfosURL {channelInfosURL}")
                    self.writelog(f"[×] channel_ids={channel_ids} Error channelInfosURL {channelInfosURL}")
                    self.exitProgram()                
                
                result = channel_json.get('result')
                items = result.get('items')
                for item in items:
                    channel_infos[item['claim_id']] = item.get('value').get('title')                        
                                                        
                total_pagesChannels = result['total_pages']
                pageChannels = pageChannels + 1

                if pageChannels > total_pagesChannels:
                    hasMorePagesChannels = False

            # Add channel_title to each comment
            # Sometimes channel_id isn't found in claim_search call (eg. comment appears in comment.List but not on Odysee, and channel_id don't exist anymore)
            for comment in comments:
                comment['channel_title'] = channel_infos.get(comment['channel_id'], comment['channel_name'])

        n_comms = len(comments)
        n_base = len(root_comments)
        n_replies = len(all_replies)

        n = 1
        lvl_comments = {n: self.augment_replies(root_comments)}

        while True:
            replies_sub = self.find_replies(all_replies, lvl_comments[n])
            n_lvl = len(replies_sub)

            if n_lvl:
                n += 1
                lvl_comments[n] = replies_sub
            else:
                break

        indices = list(range(2, len(lvl_comments) + 1))
        indices.reverse()

        for n in indices:
            for rep in lvl_comments[n]:
                for base in lvl_comments[n-1]:
                    if rep["parent_id"] == base["comment_id"]:
                        base["sub_replies"].append(rep)

        return {"root_comments": root_comments,
                "replies": all_replies,
                "levels": lvl_comments}

    def writeComments(self, comments, indent=0):
        for num, comment in enumerate(comments, start=1):
            ch_id = comment.get("channel_id")
            # If a title hasn't been set by channel owner, title is missing so we take channel_name
            ch_name = comment.get("channel_title") if comment.get("channel_title") is not None else comment.get("channel_name")
            comm = comment["comment"]
            
            release_time = int(comment.get("timestamp"))
            publish_date_comment = datetime.fromtimestamp(release_time, self.tzinfo).strftime(self.dateFormats['dateString'])
            signing_ts = int(comment.get("signing_ts"))
            if signing_ts > comment.get("timestamp"):
                signing_ts_comment =  datetime.fromtimestamp(signing_ts, self.tzinfo).strftime(self.dateFormats['dateString'])   
                publish_date_comment += " (last edited on : " + signing_ts_comment + ")"

            line = publish_date_comment + " " + ch_name + " " + "(" + ch_id + ") : " + comm
            indent_line = Indent()
            indent_line.add(line, indent)
            self.writeresult(str(indent_line))
            self.writeresult('\n')

            if ("replies" in comment
                    and "sub_replies" in comment
                    and comment["sub_replies"]):
                self.writeComments(comment["sub_replies"], indent=indent+self.indentReply)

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

        pageClaims = 1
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
                dataClaimsURL['params']['page'] = pageClaims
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
                        errorClaimSearch = False

                    if errorClaimSearch is True and attempt < max_retries:
                        time.sleep(backoff_factor * (2 ** (attempt - 1)) * timeout)
                        
                except Exception as e:
                    print(f"[×] Error claimsURL {claimsURL} : {e}")
                    self.writelog(f"[×] Error claimsURL {claimsURL} : {e}")
                    errorClaimSearch = False

            if errorClaimSearch is True:
                print(f"[×] Error after {max_retries} retries claimsURL {claimsURL}")
                self.writelog(f"[×] Error after {max_retries} retries claimsURL {claimsURL}")
                self.exitProgram()
                
            result = claims_json.get('result')
            items = result.get('items')
            total_pagesClaims = result.get('total_pages')

            for item in items:
                claimsChannel.append(item)                

            pageClaims = pageClaims + 1
            if pageClaims > total_pagesClaims:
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

            print("Date : " + dateContent_text)
            self.writeresult("Date : " + dateContent_text)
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

            # Get all comments, copied from https://github.com/belikor/lbrytools/comment_list.py functions with small edits
            pageComments = 1
            total_pagesComments = 1
            hasMorePagesComments = True

            self.writeresult("Comments :\n")

            if claim_id_additionnalreq is not None:
                time.sleep(2)
                while hasMorePagesComments is True:
                    commentsRequest = self.getComments(self.auth_token, claim_id_additionnalreq, pageComments)
                    if commentsRequest is None:
                        self.exitProgram()

                    # Sometimes 'items' key isn't present
                    comments = commentsRequest.get('items', [])

                    comments = self.arrange_comments(self.auth_token, comments)
                    self.writeComments(comments['root_comments'])
                    total_pagesComments = commentsRequest['total_pages']                       

                    pageComments = pageComments + 1
                    if pageComments > total_pagesComments:
                        hasMorePagesComments = False

                    time.sleep(2)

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

    # Format
    tz = "Europe/Paris"
    dateFormats = {"dateString": "%d/%m/%Y %H:%M:%S", "dateDBString": "%Y-%m-%d %H:%M:%S", "dateFileString": "%d%m%Y%H%M%S"}
    
    # Launch
    program = Program(idchannel, handlechannel, auth_token, impersonateBrowser, tz, dateFormats)
    program.main()

