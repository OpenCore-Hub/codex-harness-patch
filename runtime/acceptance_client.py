"""Native test host with explicit IP egress policy; no source rewriting."""
from app_client import Client as NativeClient

class Client(NativeClient):
 def __init__(self,*args,loopback_port=None,**kwargs):
  profile='(version 1)(allow default)(deny network-outbound (remote ip "*:*"))'
  if loopback_port is not None:
   if not isinstance(loopback_port,int) or not 0<loopback_port<65536:raise ValueError('Invalid fixture port')
   profile+='(allow network-outbound (remote ip "localhost:'+str(loopback_port)+'"))'
  super().__init__(*args,launch_prefix=['/usr/bin/sandbox-exec','-p',profile],**kwargs)
