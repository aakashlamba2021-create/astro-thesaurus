import json
L=json.load(open('/home/user/mock2/site/data.json'))['land'];out=[]
for poly in L:
    for r in poly:
        P=[];x=None
        for i in range(0,len(r),2):
            X,Y=r[i],r[i+1]
            if x is None:x=px=X
            else:
                d=X-px
                if Y>-890:d-=round(d/3600)*3600
                x+=d;px=X
            q=(round(x/5),round(Y/5))
            if not P or P[-1]!=q:P.append(q)
        if len(P)<4 or max(p[0] for p in P)-min(p[0] for p in P)<3:continue
        s='%d,%d,'%P[0];a=P[0]
        for b in P[1:]:
            n=max(1,-(-max(abs(b[0]-a[0]),abs(b[1]-a[1]))//12))
            for k in range(1,n+1):
                q=(a[0]+round((b[0]-a[0])*k/n),a[1]+round((b[1]-a[1])*k/n)) 
                p0=a if k==1 else prev
                s+=chr(77+q[0]-p0[0])+chr(77+q[1]-p0[1]);prev=q
            a=b
        out.append(s)
t=';'.join(out);print(len(out),len(t),set(t)&set('\\\'"<&'));open('coast.txt','w').write(t)
