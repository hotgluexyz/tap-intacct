"""
API Base class with util functions
"""
import backoff
import base64
import datetime as dt
import json
import os
import re
import uuid
from typing import Dict, List, Union, Optional
from urllib.parse import unquote
import copy

import requests
import xmltodict
from dateutil.relativedelta import relativedelta

import singer

from tap_intacct.exceptions import (
    ExpiredTokenError,
    InternalServerError,
    InvalidTokenError,
    NoPrivilegeError,
    NotFoundItemError,
    SageIntacctSDKError,
    WrongParamsError,
    InvalidRequest,
    AuthFailure
)
from tap_intacct.const import (
    DEFAULT_ID_CHUNK_SIZE,
    DEFAULT_ID_PAGE_SIZE,
    GET_BY_DATE_FIELD,
    ID_CHUNK_KEYS,
    ID_CHUNKED_STREAMS,
    INTACCT_OBJECTS,
    KEY_PROPERTIES,
    MAX_PAGE_SIZE,
    REP_KEYS,
)

from http.client import RemoteDisconnected
from bs4 import BeautifulSoup

class PleaseTryAgainLaterError(Exception):
    pass

from .const import GET_BY_DATE_FIELD, INTACCT_OBJECTS, KEY_PROPERTIES, REP_KEYS

logger = singer.get_logger()


def _positive_id_chunk_param(value: Optional[int], default: int, name: str) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer, got {value!r}")
    return value


class InvalidXmlResponse(Exception):
    pass
class BadGatewayError(Exception):
    pass
class OfflineServiceError(Exception):
    pass
class RateLimitError(Exception):
    pass
class CloudflareError(Exception):
    """Raised when Cloudflare challenge/error page is encountered."""
    pass

def extract_text_from_html(content: str) -> str:
    soup = BeautifulSoup(content, 'html.parser')
    text = '- '.join(soup.stripped_strings)
    return text

def _format_date_for_intacct(datetime: dt.datetime, stream: Optional[str] = None) -> str:
    """
    Intacct expects datetimes in a 'MM/DD/YY HH:MM:SS' string format.
    Args:
        datetime: The datetime to be converted.

    Returns:
        'MM/DD/YY HH:MM:SS' formatted string.
    """
    if stream and stream == "general_ledger_journal_entry_lines":
        return datetime.strftime('%m/%d/%Y')

    return datetime.strftime('%m/%d/%Y %H:%M:%S')


class SageIntacctSDK:
    """The base class for all API classes."""

    def __init__(
        self,
        api_url: str,
        company_id: str,
        sender_id: str,
        sender_password: str,
        user_id: str,
        user_password: str,
        headers: Dict,
    ):
        self.__api_url = api_url
        self.__company_id = company_id
        self.__sender_id = sender_id
        self.__sender_password = sender_password
        self.__user_id = user_id
        self.__user_password = user_password
        self.__headers = headers

        """
        Initialize connection to Sage Intacct
        :param sender_id: Sage Intacct sender id
        :param sender_password: Sage Intacct sender password
        :param user_id: Sage Intacct user id
        :param company_id: Sage Intacct company id
        :param user_password: Sage Intacct user password
        """
        # Initializing variables
        self._set_session_id(
            user_id=self.__user_id,
            company_id=self.__company_id,
            user_password=self.__user_password,
        )

    @backoff.on_exception(
        backoff.constant,
        CloudflareError,
        interval=90,
        jitter=backoff.full_jitter,
        max_tries=4,
    )
    @backoff.on_exception(
        backoff.expo,
        (
            BadGatewayError,
            OfflineServiceError,
            ConnectionError,
            ConnectionResetError,
            requests.exceptions.ConnectionError,
            requests.exceptions.RequestException,
            InternalServerError,
            RateLimitError,
            RemoteDisconnected,
        ),
        max_tries=8,
        factor=3,
    )
    @singer.utils.ratelimit(10, 1)
    def _set_session_id(self, user_id: str, company_id: str, user_password: str):
        """
        Sets the session id for APIs
        """

        timestamp = dt.datetime.now()
        dict_body = {
            'request': {
                'control': {
                    'senderid': self.__sender_id,
                    'password': self.__sender_password,
                    'controlid': timestamp,
                    'uniqueid': False,
                    'dtdversion': 3.0,
                    'includewhitespace': False,
                },
                'operation': {
                    'authentication': {
                        'login': {
                            'userid': user_id,
                            'companyid': company_id,
                            'password': user_password,
                        }
                    },
                    'content': {
                        'function': {
                            '@controlid': str(uuid.uuid4()),
                            'getAPISession': None,
                        }
                    },
                },
            }
        }

        response = self._post_request(dict_body, self.__api_url)

        if response['authentication']['status'] == 'success':
            session_details = response['result']['data']['api']
            self.__api_url = session_details['endpoint']
            self.__session_id = session_details['sessionid']

        else:
            raise SageIntacctSDKError('Error: {0}'.format(response['errormessage']))
        
    def clean_creds(self, key_field: str, request_body: dict):
        if request_body.get(key_field, {}).get("control", {}):
            for key, _ in request_body[key_field]["control"].items():
                request_body[key_field]["control"][key] = "***"
        
        if request_body.get(key_field, {}).get("operation", {}).get("authentication", {}):
            for key, _ in request_body[key_field]["operation"]["authentication"].items():
                request_body[key_field]["operation"]["authentication"][key] = "***"
        
        return request_body

    def _post_request(self, dict_body: dict, api_url: str) -> Dict:
        """
        Create a HTTP post request.

        Parameters:
            dict_body (dict): HTTP POST body data for the wanted API.
            api_url (str): Url for the wanted API.

        Returns:
            A response from the request (dict).
        """

        api_headers = {'content-type': 'application/xml'}
        api_headers.update(self.__headers)
        body = xmltodict.unparse(dict_body)
        response = requests.post(api_url, headers=api_headers, data=body, timeout=30)

        cleaned_body = self.clean_creds("request", dict_body)

        if not response.ok:
            logger.error(f"Request to {api_url} failed with body: {cleaned_body}")

            if "cf-error-details" in response.text:
                resp_text = extract_text_from_html(response.text)
                raise CloudflareError(resp_text)

        if response.status_code == 502:
            raise BadGatewayError(
                f"Response status code: {response.status_code}, response: {response.text}"
            )
        if response.status_code == 503:
            raise OfflineServiceError(
                f"Response status code: {response.status_code}, response: {response.text}"
            )
        if response.status_code == 429:
            raise RateLimitError(
                f"Response status code: {response.status_code}, response: {response.text}"
            )

        try:
            parsed_xml = xmltodict.parse(response.text)
            parsed_response = json.loads(json.dumps(parsed_xml))
        except:
            if "cf-error-details" in response.text:
                resp_text = extract_text_from_html(response.text)
                raise CloudflareError(resp_text)
            logger.error(f"Unable to parse response: {response.text}")
            raise InvalidXmlResponse(
                f"Response status code: {response.status_code}, response: {response.text}"
            )
        
        # clean response
        cleaned_response = copy.deepcopy(parsed_response)
        cleaned_response = self.clean_creds("response", cleaned_response)

        if response.status_code == 200:
            if parsed_response['response']['control']['status'] == 'success':
                api_response = parsed_response['response']['operation']

            if parsed_response['response']['control']['status'] == 'failure':
                logger.info(f"Request to {api_url} failed with body: {cleaned_body}")
                exception_msg = self.decode_support_id(
                    parsed_response['response']['errormessage']
                )
                error = exception_msg.get("error", {})
                msg = (
                    error.get("description2") if isinstance(error, dict)
                    else error[0].get("description2") if isinstance(error, list) and error
                    else None
                ) or "Some of the parameters are wrong"
                msg = re.sub(r'\s*\[Support ID:[^\]]*\]', '', msg).strip()
                raise WrongParamsError(
                    msg, exception_msg
                )

            if api_response['authentication']['status'] == 'failure':
                raise InvalidTokenError(
                    'Invalid token / Incorrect credentials',
                    api_response['errormessage'],
                )

            if api_response['result']['status'] == 'success':
                return api_response
            
            logger.error(f"Intacct error response: {cleaned_response}, request body: {cleaned_body}")
            error = api_response.get('result', {}).get('errormessage', {}).get('error', {})
            desc_2 = error.get("description2") if isinstance(error, dict) else error[0].get("description2") if isinstance(error, list) and error else ""

            query_object = (
                dict_body.get("request", {})
                .get("operation", {})
                .get("content", {})
                .get("function", {})
                .get("query", {})
                .get("object")
            )
            if (
                api_response['result']['status'] == 'failure'
                and error
                and "There was an error processing the request" in desc_2
                and query_object == "AUDITHISTORY"
            ):
                return {"result": "skip_and_paginate"}

        exception_msg = parsed_response.get("response", {}).get("errormessage", {}).get("error", {})
        correction = exception_msg.get("correction", {})
        
        logger.info(f"Request to {api_url} failed with response: {cleaned_response}")
        if response.status_code == 400:
            if exception_msg.get("errorno") == "GW-0011":
                raise AuthFailure(f'One or more authentication values are incorrect. Response:{cleaned_response}')
            raise InvalidRequest("Invalid request", cleaned_response)            

        if response.status_code == 401:
            raise InvalidTokenError(
                f'Invalid token / Incorrect credentials. Response: {cleaned_response}'
            )

        if response.status_code == 403:
            raise NoPrivilegeError(
                f'Forbidden, the user has insufficient privilege. Response: {cleaned_response}'
            )

        if response.status_code == 404:
            raise NotFoundItemError(f'Not found item with ID. Response: {cleaned_response}')

        if response.status_code == 498:
            raise ExpiredTokenError(f'Expired token, try to refresh it. Response: {cleaned_response}')

        if response.status_code == 500:
            raise InternalServerError(f'Internal server error. Response: {cleaned_response}')

        if correction and 'Please Try Again Later' in correction:
            raise PleaseTryAgainLaterError(cleaned_response)

        raise SageIntacctSDKError('Error: {0}'.format(cleaned_response))

    def support_id_msg(self, errormessages) -> Union[List, Dict]:
        """
        Finds whether the error messages is list / dict and assign type and error assignment.

        Parameters:
            errormessages (dict / list): error message received from Sage Intacct.

        Returns:
            Error message assignment and type.
        """
        error = {}
        if isinstance(errormessages['error'], list):
            error['error'] = errormessages['error'][0]
            error['type'] = 'list'
        elif isinstance(errormessages['error'], dict):
            error['error'] = errormessages['error']
            error['type'] = 'dict'

        return error

    def decode_support_id(self, errormessages: Union[List, Dict]) -> Union[List, Dict]:
        """
        Decodes Support ID.

        Parameters:
            errormessages (dict / list): error message received from Sage Intacct.

        Returns:
            Same error message with decoded Support ID.
        """
        support_id_msg = self.support_id_msg(errormessages)
        data_type = support_id_msg['type']
        error = support_id_msg['error']
        message = None
        if error and error.get('description2'):
            message = error['description2']
            support_id = re.search('Support ID: (.*)]', message)
            if support_id and support_id.group(1):
                decoded_support_id = unquote(support_id.group(1))
                message = message.replace(support_id.group(1), decoded_support_id)

        if message is not None and data_type == 'list':
            errormessages['error'][0]['description2'] = message
        elif message is not None and data_type == 'dict':
            errormessages['error']['description2'] = message

        return errormessages
    

    @backoff.on_exception(
        backoff.constant,
        CloudflareError,
        interval=90,
        jitter=backoff.full_jitter,
        max_tries=4,
    )
    @backoff.on_exception(
        backoff.expo,
        (
            BadGatewayError,
            OfflineServiceError,
            ConnectionError,
            ConnectionResetError,
            requests.exceptions.ConnectionError,
            requests.exceptions.RequestException,
            InternalServerError,
            RateLimitError,
            RemoteDisconnected,
        ),
        max_tries=8,
        factor=3,
    )
    @singer.utils.ratelimit(10, 1)
    def format_and_send_request(self, data: Dict, is_attachments: bool = False) -> Union[List, Dict]:
        """
        Format data accordingly to convert them to xml.

        Parameters:
            data (dict): HTTP POST body data for the wanted API.

        Returns:
            A response from the _post_request (dict).
        """

        key = next(iter(data))
        if is_attachments:
            object_type = 'supdoc'
        elif key == 'getDimensions':
            object_type = 'getDimensions'
        else:
            object_type = data[key]['object']
        timestamp = dt.datetime.now()

        dict_body = {
            'request': {
                'control': {
                    'senderid': self.__sender_id,
                    'password': self.__sender_password,
                    'controlid': timestamp,
                    'uniqueid': False,
                    'dtdversion': 3.0,
                    'includewhitespace': False,
                },
                'operation': {
                    'authentication': {'sessionid': self.__session_id},
                    'content': {
                        'function': {'@controlid': str(uuid.uuid4()), key: data[key]}
                    },
                },
            }
        }
        with singer.metrics.http_request_timer(endpoint=object_type):
            response = self._post_request(dict_body, self.__api_url)
        return response['result']


    def get_by_date(
        self,
        *,
        object_type: str,
        fields: List[str],
        from_date: dt.datetime,
        to_date: dt.datetime,
        is_custom_object: bool = False,
        _chunked: bool = False,
        probe: bool = False,
        full_sync: bool = False,
        chunk_size: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> List[Dict]:
        """
        Get multiple objects of a single type from Sage Intacct, filtered by GET_BY_DATE_FIELD (WHENMODIFIED) date.

        Returns:
            List of Dict in object_type schema.
        """
        # GLDETAIL is a view and WHENMODIFIED is often heavily clustered (e.g. 1.6M rows
        # modified on a single day), so date chunking can't bound the request cost.
        # On full syncs, chunk by GLENTRYKEY ranges instead (see HGI-11784).
        if object_type in ID_CHUNKED_STREAMS and full_sync and not _chunked and not probe:
            yield from self._get_by_id_chunks(
                object_type=object_type,
                fields=fields,
                from_date=from_date,
                to_date=to_date,
                chunk_size=_positive_id_chunk_param(
                    chunk_size, DEFAULT_ID_CHUNK_SIZE, "id_chunk_size"
                ),
                page_size=min(
                    _positive_id_chunk_param(
                        page_size, DEFAULT_ID_PAGE_SIZE, "id_chunk_page_size"
                    ),
                    MAX_PAGE_SIZE,
                ),
            )
            return

        # Chunk GLENTRY by year so offset stays shallow on full syncs.
        if object_type == "general_ledger_journal_entry_lines" and not _chunked and not probe:
            cursor = from_date
            while cursor <= to_date:
                # yearly
                next_start = cursor.replace(
                    month=1, day=1, hour=0, minute=0, second=0, microsecond=0
                ) + relativedelta(years=1)
                chunk_end = min(next_start - dt.timedelta(microseconds=1), to_date)
                yield from self.get_by_date(
                    object_type=object_type,
                    fields=fields,
                    from_date=cursor,
                    to_date=chunk_end,
                    is_custom_object=is_custom_object,
                    _chunked=True,
                )
                cursor = next_start
            return

        # if stream is an audit_history stream filter by object type
        if object_type.startswith("audit_history"):
            filter_table = object_type.split("audit_history_")[-1]
            filter_table_value = INTACCT_OBJECTS[filter_table].lower()
            object_type = "audit_history"   

        intacct_object_type = INTACCT_OBJECTS[object_type] if not is_custom_object else object_type
        total_intacct_objects = []
        pk = KEY_PROPERTIES[object_type][0] if not is_custom_object else "id"
        rep_key = REP_KEYS.get(object_type, GET_BY_DATE_FIELD) if not is_custom_object else "updatedAt"


        from_date = from_date + dt.timedelta(seconds=1)
        # if it's an audit_history stream filter only created (C) and deleted (D) records
        if object_type == "audit_history":
            filter = {
                "and":{
                    'greaterthanorequalto': {
                        'field': rep_key,
                        'value': _format_date_for_intacct(from_date),
                    },
                    'lessthanorequalto': {
                        'field': rep_key,
                        'value': _format_date_for_intacct(to_date, object_type),
                    },
                    "equalto":{
                        'field': "OBJECTTYPE",
                        'value': filter_table_value,
                    },
                    "in":{
                        'field': "ACCESSMODE",
                        'value': ["C", "D"],
                    }
                }
            }
        elif object_type in ('budget_details', 'close_books'):
            filter = None
        elif rep_key == GET_BY_DATE_FIELD or rep_key == "updatedAt" or rep_key == "ENTRY_DATE":
            filter = {
                'and': {
                    'greaterthanorequalto': {
                        'field': rep_key,
                        'value': _format_date_for_intacct(from_date, object_type),
                    },
                    'lessthanorequalto': {
                        'field': rep_key,
                        'value': _format_date_for_intacct(to_date, object_type),
                    }
                }
            }
        else:
            filter = {
                'greaterthanorequalto': {
                    'field': rep_key,
                    'value': _format_date_for_intacct(from_date, object_type),
                }
            }
            
        get_count = {
            'query': {
                'object': intacct_object_type,
                'select': {'field': pk},
                'pagesize': '1',
                'options': {'showprivate': 'true'},
            }
        }

        if filter:
            get_count["query"]["filter"] = filter
            
        response = self.format_and_send_request(get_count)
        count = int(response['data']['@totalcount'])
        pagesize = 1000
        offset = 0
        while offset < count:

            data = {
                'query': {
                    'object': intacct_object_type,
                    'select': {'field': fields},
                    'options': {'showprivate': 'true'},
                    'orderby': {'order': {'field': pk, 'ascending': None}},
                    'pagesize': pagesize,
                    'offset': offset,
                }
            }

            if filter:
                data["query"]["filter"] = filter
            intacct_objects = self.format_and_send_request(data)

            if intacct_objects == "skip_and_paginate" and object_type == "audit_history":
                offset = offset + 99
                continue

            intacct_objects = intacct_objects['data'][
                intacct_object_type
            ]
            # When only 1 object is found, Intacct returns a dict, otherwise it returns a list of dicts.
            if isinstance(intacct_objects, dict):
                intacct_objects = [intacct_objects]

            for record in intacct_objects:
                yield record

            offset = offset + pagesize
            
    def _query_one(self, object_name: str, select, filt: Optional[Dict], order: Dict, pagesize: int, offset: int = 0) -> Dict:
        query = {
            'object': object_name,
            'select': {'field': select},
            'options': {'showprivate': 'true'},
            'orderby': {'order': order},
            'pagesize': pagesize,
            'offset': offset,
        }
        if filt:
            query['filter'] = filt
        return self.format_and_send_request({'query': query})

    def get_id_chunk_bounds(self, object_type: str):
        """
        Returns (min_key, max_key, total_count) of the chunk key for an ID-chunked stream,
        or None if the object has no records.
        """
        object_name = INTACCT_OBJECTS[object_type]
        key = ID_CHUNK_KEYS[object_type]
        first = self._query_one(object_name, [key], None, {'field': key, 'ascending': None}, 1)
        total = int(first['data']['@totalcount'])
        if total == 0 or object_name not in first['data']:
            return None
        last = self._query_one(object_name, [key], None, {'field': key, 'descending': None}, 1)

        def _key_of(resp):
            rec = resp['data'][object_name]
            rec = rec[0] if isinstance(rec, list) else rec
            return int(rec[key])

        return _key_of(first), _key_of(last), total

    @staticmethod
    def build_id_chunk_filter(
        object_type: str, lo: int, hi: int, from_date: dt.datetime, to_date: dt.datetime
    ) -> Dict:
        """Filter for key in [lo, hi) and rep_key within [from_date, to_date]."""
        key = ID_CHUNK_KEYS[object_type]
        rep_key = REP_KEYS.get(object_type, GET_BY_DATE_FIELD)
        return {
            'and': {
                'greaterthanorequalto': [
                    {'field': key, 'value': str(lo)},
                    {'field': rep_key, 'value': _format_date_for_intacct(from_date, object_type)},
                ],
                'lessthan': {'field': key, 'value': str(hi)},
                'lessthanorequalto': {
                    'field': rep_key,
                    'value': _format_date_for_intacct(to_date, object_type),
                },
            }
        }

    def _get_by_id_chunks(
        self,
        *,
        object_type: str,
        fields: List[str],
        from_date: dt.datetime,
        to_date: dt.datetime,
        chunk_size: int,
        page_size: int,
    ):
        """
        Full-sync reader that walks the object in disjoint, fixed-width ID ranges so that
        the number of rows matched (and therefore the cost) of each request stays bounded.
        Offset pagination inside a chunk is cheap; the cost is driven by the matched row count.
        """
        object_name = INTACCT_OBJECTS[object_type]
        pk = KEY_PROPERTIES[object_type][0]
        # Same lower bound semantics as the date-based path.
        from_date = from_date + dt.timedelta(seconds=1)

        bounds = self.get_id_chunk_bounds(object_type)
        if not bounds:
            logger.info(f"No records found for {object_type}")
            return
        min_key, max_key, unfiltered_total = bounds
        logger.info(
            f"Chunking {object_type} by {ID_CHUNK_KEYS[object_type]}: keys {min_key}..{max_key}, "
            f"{unfiltered_total} total records, chunk_size={chunk_size}, page_size={page_size}"
        )

        total_matched = 0
        total_yielded = 0
        for lo in range(min_key, max_key + 1, chunk_size):
            hi = lo + chunk_size
            filt = self.build_id_chunk_filter(object_type, lo, hi, from_date, to_date)
            offset = 0
            count = None
            chunk_yielded = 0
            while count is None or offset < count:
                response = self._query_one(
                    object_name, fields, filt, {'field': pk, 'ascending': None}, page_size, offset
                )
                if count is None:
                    count = int(response['data']['@totalcount'])
                    total_matched += count
                    logger.info(
                        f"{object_type} chunk [{lo}, {hi}): {count} records"
                    )
                    if count == 0:
                        break
                records = response['data'].get(object_name, [])
                # When only 1 object is found, Intacct returns a dict, otherwise it returns a list of dicts.
                if isinstance(records, dict):
                    records = [records]
                for record in records:
                    chunk_yielded += 1
                    yield record
                if not records:
                    break
                offset += page_size
            if chunk_yielded != count:
                logger.warning(
                    f"{object_type} chunk [{lo}, {hi}): expected {count} records but received {chunk_yielded}"
                )
            total_yielded += chunk_yielded

        logger.info(
            f"{object_type}: chunk totals matched={total_matched}, yielded={total_yielded}, "
            f"unfiltered total={unfiltered_total}"
        )
        if total_yielded != total_matched:
            logger.warning(f"{object_type}: yielded {total_yielded} records but chunk counts summed to {total_matched}")

    def persist_attachments(self, supdoc_id: str, object_name: str, output_dir: str):
        """
        Get attachments for a given object type and record number.
        
        Parameters:
            supdoc_id (str): The record number to fetch attachments for
            object_name (str): The object/stream name (e.g., 'accounts_payable_bills')
            output_dir (str): Directory to save attachment files
            
        Returns:
            List of attachment metadata with file paths
        """
        data = {
            'get': {
                '@object': 'supdoc',
                '@key': supdoc_id,
            }
        }
        
        response = self.format_and_send_request(data, is_attachments=True)
        if not response.get('data') or not response["data"].get("supdoc"):
            return []
        
        supdoc = response['data']['supdoc']
        attachments_info = []
        
        # Handle both single attachment and multiple attachments
        attachments = supdoc.get('attachments', {})
        if not attachments:
            return []

        # Normalize to list if single attachment
        attachment_list = attachments.get('attachment', [])
        if isinstance(attachment_list, dict):
            attachment_list = [attachment_list]
            
        if attachment_list:
            # Create output directory if it doesn't exist
            os.makedirs(output_dir, exist_ok=True)

        # Iterate over attachments and decode base64 data
        for idx, attachment in enumerate(attachment_list):
            attachment_name = attachment.get('attachmentname', f'attachment_{idx}')
            attachment_type = attachment.get('attachmenttype', '')
            attachment_data = attachment.get('attachmentdata', '')

            if attachment_data:
                try:
                    # Create filename with format: {attachmentname}.{attachment_type}
                    # If attachment_name already has extension, don't add attachment_type
                    if attachment_type and not attachment_name.endswith(f'.{attachment_type}'):
                        filename = f"{attachment_name}.{attachment_type}"
                    else:
                        filename = attachment_name
                    
                    file_path = os.path.join(output_dir, filename)

                    if os.path.exists(file_path):
                        logger.info(f"Attachment already exists: {file_path}")
                        continue

                    # Decode base64 data
                    decoded_data = base64.b64decode(attachment_data)

                    # Write to file
                    with open(file_path, 'wb') as f:
                        f.write(decoded_data)

                    logger.info(f"Saved attachment: {file_path}")

                    # Store metadata
                    attachments_info.append({
                        'attachment_id': supdoc_id,
                        'attachment_name': attachment_name,
                        'attachment_type': attachment_type,
                        'file_path': file_path,
                        'size_bytes': len(decoded_data)
                    })

                except Exception as e:
                    logger.error(f"Error saving attachment {attachment_name} for record {supdoc_id}: {e}")

        return attachments_info
        
    def get_sample(self, intacct_object: str):
        """
        Get a sample of data from an endpoint, useful for determining schemas.
        Returns:
            List of Dict in objects schema.
        """
        data = {
            'readByQuery': {
                'object': intacct_object.upper(),
                'fields': '*',
                'query': None,
                'pagesize': '10',
            }
        }

        return self.format_and_send_request(data)['data'][intacct_object.lower()]

    def get_fields_data_using_schema_name(self, object_type: str):
        """
        Function to fetch fields data for a given object by taking the schema name through
        the API call.This function helps query via the api for any given schema name
        Returns:
            List of Dict in object_type schema.
        """
        intacct_object_type = INTACCT_OBJECTS[object_type]

        # First get the count of object that will be synchronized.
        get_fields = {
            'lookup': {
                'object': intacct_object_type
            }
        }

        response = self.format_and_send_request(get_fields)
        return response
    
    def get_dimensions(self) -> List[Dict]:
        """
        Get list of dimensions using getDimensions API.
        This API doesn't support lookup or query methods.
        
        Returns:
            List of dimension objects
        """
        data = {
            'getDimensions': None
        }
        
        response = self.format_and_send_request(data)
        dimensions_data = response.get('data', {}).get('dimensions', {}).get('dimension', [])
        
        # Ensure it's always a list
        if isinstance(dimensions_data, dict):
            dimensions_data = [dimensions_data]

        return dimensions_data
    
    def get_dimension_values(self, fields: List[str], from_date: dt.datetime, to_date: dt.datetime) -> List[Dict]:
        """
        Get list of dimension values using getDimensionValues API.
        This API doesn't support lookup or query methods.
        
        Returns:
            List of dimension value objects
        """
        dimensions = self.get_dimensions()
        
        if "dimensionType" in fields:
            fields.remove("dimensionType")
        
        for dimension in dimensions:
            if dimension.get('userDefinedDimension') == 'true':
                dimension_type = dimension.get('objectName')
                for record in self.get_by_date(
                        object_type=dimension_type,
                        fields=fields,
                        from_date=from_date,
                        is_custom_object=True,
                        to_date=to_date
                    ):
                    # Add dimensionType to the record
                    record['dimensionType'] = dimension_type
                    yield record

def get_client(
    *,
    api_url: str,
    company_id: str,
    sender_id: str,
    sender_password: str,
    user_id: str,
    user_password: str,
    headers: Dict,
) -> SageIntacctSDK:
    """
    Initializes and returns a SageIntacctSDK object.
    """
    connection = SageIntacctSDK(
        api_url=api_url,
        company_id=company_id,
        sender_id=sender_id,
        sender_password=sender_password,
        user_id=user_id,
        user_password=user_password,
        headers=headers,
    )

    return connection
