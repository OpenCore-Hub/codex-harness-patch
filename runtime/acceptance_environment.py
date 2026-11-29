"""Keep local HTTP fixtures out of the operator's external proxy."""
def with_loopback_bypass(environment):
 result=dict(environment)
 bypass=','.join(value for value in [result.get('NO_PROXY',''),result.get('no_proxy',''),'localhost','127.0.0.1','::1','[::1]'] if value)
 result.update(NO_PROXY=bypass,no_proxy=bypass)
 return result
