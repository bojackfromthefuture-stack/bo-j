import numpy as np
from scipy.stats import binom
I2=np.eye(2); X=np.array([[0,1],[1,0]]); Z=np.diag([1.,-1]); PAULI=[I2,X,Z,X@Z]
phi=np.array([1,0,0,1])/np.sqrt(2)
def ket(b): v=np.zeros(2); v[b]=1; return np.outer(v,v)
def lloyd_inbox(rhoBF, m, p):
    """inbox B measured in Z; sender Bell-measures (M,F); Lloyd weights 1 (o=00) or p."""
    rho=np.kron(ket(m),rhoBF).reshape(2,2,2,2,2,2).transpose(0,2,1,3,5,4).reshape(8,8)  # M F B
    num=den=0
    for o,s in enumerate(PAULI):
        b=np.kron(I2,s)@phi; w=1.0 if o==0 else p
        for r in (0,1):
            P=np.kron(np.outer(b,b),ket(r)); pr=np.trace(P@rho@P).real
            den+=w*pr; num+=w*pr*(r==m)
    return num/den
p=1e-2
bell=np.outer(phi,phi)
classical=0.5*(np.kron(ket(0),ket(0))+np.kron(ket(1),ket(1)))          # B=r, F=|r> : a classical copy
dephF=0.5*bell+0.5*np.kron(I2,Z)@bell@np.kron(I2,Z)                    # far half fully dephased
print("1. inbox match under Lloyd, p=0.01:  Bell pair %.6f | classical copy %.6f | fully dephased pair %.6f"
      %(np.mean([lloyd_inbox(bell,m,p) for m in (0,1)]),np.mean([lloyd_inbox(classical,m,p) for m in (0,1)]),np.mean([lloyd_inbox(dephF,m,p) for m in (0,1)])))
T1=150; T=100; print("2. T1-only bit-flip prediction at 100 us, T1=150 us: %.3f  (simulated FakeTorino calibration g/2 = %.3f; not real hardware)"%(0.5*(1-np.exp(-T/T1)),0.51/2))
z5=1-binom.cdf(0,1,1)  # placeholder
from scipy.stats import norm
alpha=norm.sf(5)
def exact_slots(q):
    for n in range(2,2000):
        k=int(binom.isf(alpha,n,0.5))+1      # smallest k with P(X>=k|1/2)<=alpha
        while binom.sf(k-1,n,0.5)>alpha: k+=1
        if binom.sf(k-1,n,q)>=0.5: return n
for g,pp in [(0,1e-4),(0.02,1e-4),(0.2,1e-3),(0.5,1e-2)]:
    q=((1+pp)-(g/2)*(1-pp))/(1+3*pp)
    print("3. exact binomial 5-sigma, 50%% power: g=%-4s p=%-6s -> %d slots"%(g,pp,exact_slots(q)))
# Deutsch: CR = inbox (already measured classical r) and failure indicator; loop qubit L flipped when failure (classical control)
def deutsch_inbox(m):
    # chronology-respecting distribution of (r,o) is the Born distribution; the loop only receives a classically controlled X
    rho=np.kron(ket(m),bell).reshape(2,2,2,2,2,2).transpose(0,2,1,3,5,4).reshape(8,8)
    pr={}
    for o,s in enumerate(PAULI):
        b=np.kron(I2,s)@phi
        for r in (0,1):
            P=np.kron(np.outer(b,b),ket(r)); pr[(r,o)]=np.trace(P@rho@P).real
    pfail=sum(v for (r,o),v in pr.items() if o!=0)
    # Deutsch fixed point of L under channel  rho_L -> (1-pfail) rho_L + pfail X rho_L X : any rho with <X>-symmetric part; e.g. I/2
    # Iterate the loop map from a pure start and check it converges to a fixed point (I/2 when 0 < pfail < 1).
    sig=np.diag([1.0,0.0])
    for _ in range(2000): sig=(1-pfail)*sig+pfail*X@sig@X
    assert np.allclose(sig,(1-pfail)*sig+pfail*X@sig@X), "not a fixed point"
    # The loop only receives a classically controlled X; nothing acts back on CR. So P(r) is the Born value for
    # every fixed point sig: the fixed point is found and checked, but it cannot change the inbox statistics.
    return sum(v for (r,o),v in pr.items() if r==m), sig
(p0,s0),(p1,s1)=deutsch_inbox(0),deutsch_inbox(1)
print("4. Deutsch rule: loop fixed point diag = %s (checked); P(r=m) = %.6f for m=0, %.6f for m=1,"
      " independent of the fixed point"%(np.round(np.diag(s0).real,6),p0,p1))
