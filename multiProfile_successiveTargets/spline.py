import numpy as np
from scipy import interpolate
from matplotlib import pyplot as plt

#        1 +--------------------------------------------------------------------+
#          |                           *****     ****                           |
#          |                       **** (0.5,ytop1)  *****                      |
#          |                  *****                       ****                  |
#      0.8 |             *****              *****             *****             |
#          |         ****               ****     ****              ****         |
#      (xtop,ytop2)***               ****           ****              ***(1-xtop,ytop2)
#          |      *             ****     (0.5,ybot2)     ****             *     |
#      0.6 |     *          ****                             ****         *     |
#          |     *       ***                                     **        *    |
#          |    *       * (xbot,ybot1)             (1-xbot,ybot1 ) *       *    |
#          |    *     **                                            **      *   |
#      0.4 |   *     *                                                *     *   |
#          |   *    *                                                  *     *  |
#          |  *    *                                                    **   *  |
#          |  *  **                                                       *   * |
#      0.2 | *  *                                                          *  * |
#          | * *                                                            *  *|
#          |***                                                              ***|
#    (0,0) |*                                                                  *|(1,0)
#        0 +--------------------------------------------------------------------+
#          0            0.2           0.4          0.6           0.8            1

xtop=0.3#0.2873757933#.2#absolute
xbot=0.2*(0.5-xtop)+xtop#.01+xtop#absolute

ytop1=1#absolute
ytop2=0.9#0.8877892325*ytop1#.8*ytop1#relative
ybot1=0.65*ytop2#.7*ytop2#relative
ybot2=0.2*(ytop1-ybot1)+ybot1#0.3465252401*(ytop1-ybot1)+ybot1#.5*(ytop1-ybot1)+ybot1#relative

ytop1Thick=0.2#0.3099640064#0.35

#x = np.array([0,  xtop,    .5, 1-xtop, 1,1-xbot,    .5,  xbot, 0])
#y = np.array([0, ytop2, ytop1,  ytop2, 0, ybot1, ybot2, ybot1, 0])

x = np.array([1, 1-xtop,    .5,  xtop,0, xbot,    .5, 1-xbot, 1])
y = np.array([0,  ytop2, ytop1, ytop2,0,ybot1, ybot2,  ybot1, 0])

# fit splines to x=f(u) and y=g(u), treating both as periodic. also note that s=0
# is needed in order to force the spline fit to pass through all the input points.
tck, u = interpolate.splprep([x, y], s=0, per=True)

# evaluate the spline fits for 1000 evenly spaced distance values
xi, yi = interpolate.splev(np.linspace(0, 1, 1000), tck)

xi=xi-min(xi)
xi/=max(xi)
yi*=ytop1Thick

profil=np.vstack((xi,yi))

np.savetxt('profile0',profil.T)

#plot the result
fig, ax = plt.subplots(1, 1)
#ax.plot(x, y, 'or')
ax.plot(xi, yi, '-b')

### BOX
offset=.05
x = np.array([1+offset/2, 1-xtop+3*offset,    .5,  xtop-3*offset,-offset/2,offset/2, xbot+offset,    .5, 1-xbot-offset, 1-offset/2,1+offset/2])
y = np.array([-offset/10,  ytop2+6*offset, ytop1+offset, ytop2+6*offset,-offset/10,-offset/10,ybot1-offset, ybot2-offset,  ybot1-offset, -offset/10,-offset/10])

# fit splines to x=f(u) and y=g(u), treating both as periodic. also note that s=0
# is needed in order to force the spline fit to pass through all the input points.
tck, u = interpolate.splprep([x, y], u=np.linspace(0,1,len(x)), s=0, per=True)

# evaluate the spline fits for 1000 evenly spaced distance values
#xi, yi = interpolate.splev(np.linspace(0, 1, 21), tck)

xi, yi = interpolate.splev([
0.,	.05,	0.1,	.15,	#topRight
.25,	0.3,	.35,	.4,	#topLeft
.5,	.525,	.55,	.6,	#bottomLeft
.8,	.85,	.875,	.9, 	#bottomRight
1.
], tck)
#xi, yi = interpolate.splev([
#0.,	.05,	0.1,	.15, 	0.19,	#topRight
#0.21, 	.25,	0.3,	.35,	.4,	#topLeft
#.5,	.525,	.55,	.6,	0.65,	#bottomLeft
#0.75,	.8,	.85,	.875,	.9, 	#bottomRight
#1.
#], tck)
yi*=ytop1Thick
yi-=0.005

ax.plot(xi, yi, 'or')
ax.plot(xi, yi, '-b')

box=np.vstack((xi,yi))

ax.plot(*profil, '-b')
ax.plot(*box, '-b')
ax.set_aspect('equal', adjustable='box')
#plt.show()

np.savetxt('box0',box.T[:-1])




